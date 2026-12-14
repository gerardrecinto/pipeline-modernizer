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
	mavenImage   = "maven:3.9.9-eclipse-temurin-21"
	pythonImage  = "python:3.12-slim"
	trivyImage   = "aquasec/trivy:0.77.0"
	semgrepImage = "semgrep/semgrep:1.189.0"
	helmImage    = "alpine/helm:3.19.0"
	promImage    = "prom/prometheus:v3.5.0"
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

// Build the service image from app/Dockerfile.
func (m *Pipeline) Image(
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) *dagger.Container {
	return source.Directory("app").DockerBuild()
}

func trivy() *dagger.Container {
	return dag.Container().
		From(trivyImage).
		WithMountedCache("/root/.cache/trivy", dag.CacheVolume("trivy-db"))
}

// Software composition analysis, secrets and misconfiguration (Dockerfile, Helm, Kubernetes) with Trivy.
// Fails on any HIGH or CRITICAL finding.
func (m *Pipeline) Scan(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return trivy().
		WithDirectory("/src", source).
		WithWorkdir("/src").
		WithExec([]string{"trivy", "fs", "--scanners", "vuln,secret,misconfig", "--severity", "HIGH,CRITICAL", "--exit-code", "1", "--ignorefile", ".trivyignore", "--skip-dirs", "dagger/internal,examples/legacy", "."}).
		Stdout(ctx)
}

// Vulnerability scan of the built image. Fails on any HIGH or CRITICAL finding.
func (m *Pipeline) ScanImage(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return trivy().
		WithMountedFile("/image.tar", m.Image(source).AsTarball()).
		WithExec([]string{"trivy", "image", "--input", "/image.tar", "--severity", "HIGH,CRITICAL", "--ignore-unfixed", "--exit-code", "1"}).
		Stdout(ctx)
}

// Static application security testing with Semgrep over the Java and Python code.
func (m *Pipeline) Sast(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return dag.Container().
		From(semgrepImage).
		WithDirectory("/src", source).
		WithWorkdir("/src").
		WithExec([]string{"semgrep", "scan", "--config", "p/java", "--config", "p/python", "--error", "--metrics=off", "--exclude", "examples/legacy", "app", "pipelinectl"}).
		Stdout(ctx)
}

// Lint and render the Helm chart.
func (m *Pipeline) Helm(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	return dag.Container().
		From(helmImage).
		WithDirectory("/src", source.Directory("deploy/helm")).
		WithWorkdir("/src").
		WithExec([]string{"helm", "lint", "--strict", "demo-service"}).
		WithExec([]string{"helm", "template", "demo-service", "demo-service"}).
		Stdout(ctx)
}

// Check the Prometheus text output and the alert rules with promtool.
func (m *Pipeline) Observability(ctx context.Context,
	// +defaultPath="/"
	// +ignore=[".git", "dagger/internal"]
	source *dagger.Directory,
) (string, error) {
	prom := python(source).
		WithExec([]string{"python", "-m", "pipelinectl", "metrics", "/tmp/builds.json", "--sample"}).
		WithExec([]string{"sh", "-c", "python -m pipelinectl metrics /tmp/builds.json --prometheus --pipeline demo-service > /tmp/m.prom"}).
		File("/tmp/m.prom")
	return dag.Container().
		From(promImage).
		WithMountedFile("/m.prom", prom).
		WithDirectory("/o", source.Directory("deploy/observability")).
		WithEntrypoint([]string{}).
		WithExec([]string{"sh", "-c", "promtool check metrics < /m.prom && promtool check rules /o/pipeline-alerts.yml"}).
		Stdout(ctx)
}

// Run every check in parallel and report each result.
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
		{"helm", func() (string, error) { return m.Helm(ctx, source) }},
		{"observability", func() (string, error) { return m.Observability(ctx, source) }},
		{"scan", func() (string, error) { return m.Scan(ctx, source) }},
		{"sast", func() (string, error) { return m.Sast(ctx, source) }},
		{"scan-image", func() (string, error) { return m.ScanImage(ctx, source) }},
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
