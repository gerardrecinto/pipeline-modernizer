// The pipeline-modernizer checks as a Dagger module: the same build, tests and
// pipeline assessment that the Jenkins, GitHub Actions, Azure and Cloud Build
// files run, as containers that behave the same on a laptop and in CI.

package main

import (
	"context"
	"dagger/pipeline/internal/dagger"
	"fmt"
	"strings"
	"sync"
)

type Pipeline struct{}

const (
	mavenImage  = "maven:3.9.9-eclipse-temurin-21"
	pythonImage = "python:3.12-slim"
)

// Maven container with the dependency cache kept between runs.
func maven(source *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(mavenImage).
		WithMountedCache("/root/.m2", dag.CacheVolume("maven-repo")).
		WithDirectory("/src", source.Directory("app")).
		WithWorkdir("/src")
}

// Python container with the pipelinectl dependencies and pip cache.
func python(source *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(pythonImage).
		WithMountedCache("/root/.cache/pip", dag.CacheVolume("pip")).
		WithDirectory("/src", source).
		WithWorkdir("/src").
		WithExec([]string{"pip", "install", "--quiet", "pyyaml", "pytest"})
}

// Build and test the Java service (mvn -B verify).
func (m *Pipeline) Verify(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return maven(source).WithExec([]string{"mvn", "-B", "verify"}).Stdout(ctx)
}

// Run the pipelinectl unit tests.
func (m *Pipeline) Test(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return python(source).WithExec([]string{"python", "-m", "pytest", "-q", "tests"}).Stdout(ctx)
}

// Assess a directory of CI files. Fails on any finding, like --strict in CI.
func (m *Pipeline) Assess(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
	// Path inside the repo to assess
	// +default="examples/modern"
	path string,
) (string, error) {
	return python(source).WithExec([]string{"python", "-m", "pipelinectl", "assess", path, "--strict"}).Stdout(ctx)
}

// The packaged jar, for a later image or release step.
func (m *Pipeline) Jar(
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) *dagger.File {
	return maven(source).
		WithExec([]string{"mvn", "-B", "-q", "package", "-DskipTests"}).
		File("/src/target/demo-service-1.0.0.jar")
}

// Run Verify, Test and Assess in parallel and report each result.
func (m *Pipeline) Check(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	steps := []struct {
		name string
		run  func() (string, error)
	}{
		{"verify", func() (string, error) { return m.Verify(ctx, source) }},
		{"test", func() (string, error) { return m.Test(ctx, source) }},
		{"assess", func() (string, error) { return m.Assess(ctx, source, "examples/modern") }},
	}
	errs := make([]error, len(steps))
	var wg sync.WaitGroup
	for i, s := range steps {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, errs[i] = s.run()
		}()
	}
	wg.Wait()
	var out []string
	var failed bool
	for i, s := range steps {
		if errs[i] != nil {
			failed = true
			out = append(out, fmt.Sprintf("FAIL %s: %v", s.name, errs[i]))
		} else {
			out = append(out, "ok   "+s.name)
		}
	}
	report := strings.Join(out, "\n")
	if failed {
		return report, fmt.Errorf("checks failed:\n%s", report)
	}
	return report, nil
}
