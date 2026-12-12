pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        timeout(time: 30, unit: 'MINUTES')
    }

    environment {
        DOCKERHUB_USER = 'ajayjay2244'
        API_IMAGE = 'ajayjay2244/nexora-platform-api'
        FRONTEND_IMAGE = 'ajayjay2244/nexora-platform-frontend'
        DEPLOY_USER = 'nexora-deployer'
        DEPLOY_HOST = '192.168.1.12'
        SSH_KEY = '/var/jenkins_home/.ssh/nexora_deploy_key'
        DOCKER_WORKSPACE = '/var/lib/docker/volumes/jenkins_home/_data/workspace/NEXORA-FRESH-CI-CD'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                sh 'git log -1 --oneline'
            }
        }

        stage('Python Tests') {
            steps {
                sh '''
                    docker run --rm \
                    -v "$DOCKER_WORKSPACE:/workspace" \
                    -w /workspace \
                    python:3.12-slim \
                    sh -c "pip install --no-cache-dir -r app/requirements.txt -r app/requirements-dev.txt && PYTHONPATH=. pytest -v"
                '''
            }
        }

        stage('Build Docker Images') {
            steps {
                sh '''
                    docker build \
                    -t ${API_IMAGE}:${BUILD_NUMBER} \
                    -t ${API_IMAGE}:latest \
                    -f "$WORKSPACE/app/Dockerfile" "$WORKSPACE/app"

                    docker build \
                    -t ${FRONTEND_IMAGE}:${BUILD_NUMBER} \
                    -t ${FRONTEND_IMAGE}:latest \
                    -f "$WORKSPACE/frontend/Dockerfile" "$WORKSPACE/frontend"
                '''
            }
        }

        stage('Docker Hub Push') {
            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: 'dockerhub-creds',
                        usernameVariable: 'DOCKERHUB_USERNAME',
                        passwordVariable: 'DOCKERHUB_PASSWORD'
                    )
                ]) {
                    sh '''
                        set +x
                        printf '%s' "$DOCKERHUB_PASSWORD" |
                        docker login -u "$DOCKERHUB_USERNAME" --password-stdin

                        docker push ${API_IMAGE}:${BUILD_NUMBER}
                        docker push ${API_IMAGE}:latest

                        docker push ${FRONTEND_IMAGE}:${BUILD_NUMBER}
                        docker push ${FRONTEND_IMAGE}:latest

                        docker logout
                    '''
                }
            }
        }

        stage('Deploy to Kubernetes') {
            steps {
                sh '''
                    set -e

                    ssh -i "$SSH_KEY" \
                    -o BatchMode=yes \
                    -o StrictHostKeyChecking=yes \
                    ${DEPLOY_USER}@${DEPLOY_HOST} \
                    "export KUBECONFIG=/home/nexora-deployer/.kube/config; kubectl apply -f -" \
                    < k8s/nexora-api.yaml

                    ssh -i "$SSH_KEY" \
                    -o BatchMode=yes \
                    -o StrictHostKeyChecking=yes \
                    ${DEPLOY_USER}@${DEPLOY_HOST} \
                    "export KUBECONFIG=/home/nexora-deployer/.kube/config; kubectl apply -f -" \
                    < k8s/nexora-frontend.yaml

                    ssh -i "$SSH_KEY" \
                    -o BatchMode=yes \
                    -o StrictHostKeyChecking=yes \
                    ${DEPLOY_USER}@${DEPLOY_HOST} \
                    "export KUBECONFIG=/home/nexora-deployer/.kube/config; kubectl set image deployment/nexora-api nexora-api=${API_IMAGE}:${BUILD_NUMBER} -n nexora-fresh && kubectl set image deployment/nexora-frontend nexora-frontend=${FRONTEND_IMAGE}:${BUILD_NUMBER} -n nexora-fresh && kubectl rollout status deployment/nexora-api -n nexora-fresh --timeout=300s && kubectl rollout status deployment/nexora-frontend -n nexora-fresh --timeout=300s"
                '''
            }
        }


        stage('Application Health Verification') {
            steps {
                sh '''
                    set -eu
                    echo "========== NEXORA APPLICATION HEALTH =========="
                    docker run --rm --network host curlimages/curl:8.12.1 \
                        -fsS http://192.168.1.13:31650/ -o /dev/null
                    echo "Frontend: HTTP 200"

                    docker run --rm --network host curlimages/curl:8.12.1 \
                        -fsS http://192.168.1.13:31650/health
                    echo
                    echo "API Health: HTTP 200"

                    docker run --rm --network host curlimages/curl:8.12.1 \
                        -fsS http://192.168.1.13:31650/api/auth/csrf -o /dev/null
                    echo "Dashboard: HTTP 200"
                    echo "========== ALL HEALTH CHECKS PASSED =========="
                '''
            }
        }

        stage('Deployment Verification') {
            steps {
                sh '''
                    ssh -i "$SSH_KEY" \
                    -o BatchMode=yes \
                    -o StrictHostKeyChecking=yes \
                    ${DEPLOY_USER}@${DEPLOY_HOST} \
                    "export KUBECONFIG=/home/nexora-deployer/.kube/config; kubectl get deployments,pods,services -n nexora-fresh -o wide"
                '''
            }
        }
    }
}
