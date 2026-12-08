// Shared library step. A team's Jenkinsfile is three lines; timeouts, retention, concurrency,
// ephemeral agents and the promotion to dev live here, once.
def call(Map cfg = [:]) {
  def image = cfg.image ?: error('image is required')
  def jdk = cfg.jdk ?: '21'

  pipeline {
    agent {
      kubernetes {
        yaml """
apiVersion: v1
kind: Pod
spec:
  containers:
    - name: maven
      image: maven:3.9-eclipse-temurin-${jdk}
      command: [sleep]
      args: [infinity]
    - name: kaniko
      image: gcr.io/kaniko-project/executor:debug
      command: [sleep]
      args: [infinity]
"""
      }
    }
    options {
      timeout(time: 30, unit: 'MINUTES')
      buildDiscarder(logRotator(numToKeepStr: '30'))
      disableConcurrentBuilds(abortPrevious: true)
    }
    stages {
      stage('Build and test') {
        steps {
          container('maven') {
            dir('app') {
              sh 'mvn -B verify'
            }
          }
        }
        post {
          always {
            junit 'app/target/surefire-reports/*.xml'
          }
        }
      }
      stage('Image') {
        when { branch 'main' }
        steps {
          container('kaniko') {
            sh "/kaniko/executor --context app --destination ${image}:${env.GIT_COMMIT.take(12)}"
          }
        }
      }
      stage('Promote to dev') {
        when { branch 'main' }
        steps {
          // Argo CD watches this path. Jenkins never touches the cluster.
          sh "python3 -m pipelinectl promote deploy/overlays/dev/kustomization.yaml ${image} ${env.GIT_COMMIT.take(12)}"
          sh 'git commit -am "Deploy ${GIT_COMMIT} to dev [ci skip]" && git push origin HEAD:main'
        }
      }
    }
    post {
      always {
        cleanWs()
      }
      failure {
        echo "Build ${env.BUILD_URL} failed on ${env.BRANCH_NAME}"
      }
    }
  }
}
