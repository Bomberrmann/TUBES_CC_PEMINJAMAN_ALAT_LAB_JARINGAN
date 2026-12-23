pipeline {
    agent any

    stages {
        stage('Checkout SCM') {
            steps {
                checkout scm
            }
        }

        stage('Syntax & Integrity Test') {
            steps {
                script {
                    if (isUnix()) {
                        sh '''
                            python3 -m py_compile backend/app.py backend/database.py
                            python3 -m unittest discover -s backend/tests -p "test_database.py" -v
                            docker compose config -q
                        '''
                    } else {
                        bat '''
                            python -m py_compile backend/app.py backend/database.py
                            python -m unittest discover -s backend/tests -p "test_database.py" -v
                            docker compose config -q
                        '''
                    }
                }
            }
        }

        stage('Build & Scale Deploy') {
            steps {
                script {
                    if (isUnix()) {
                        sh 'docker compose up -d --build --scale backend=2'
                    } else {
                        bat 'docker compose up -d --build --scale backend=2'
                    }
                }
            }
        }

        stage('Health Check Verification') {
            steps {
                script {
                    if (isUnix()) {
                        sh '''
                            for i in 1 2 3 4 5; do
                                if curl -fsS http://localhost:8080/health; then
                                    echo ""
                                    exit 0
                                fi
                                echo "Menunggu Nginx siap... ($i/5)"
                                sleep 3
                            done
                            echo "Health check gagal setelah 5 percobaan."
                            exit 1
                        '''
                    } else {
                        bat '''
                            @echo off
                            setlocal enabledelayedexpansion
                            for /L %%i in (1,1,5) do (
                                curl.exe -fsS http://localhost:8080/health
                                if !errorlevel! equ 0 (
                                    echo.
                                    exit /b 0
                                )
                                echo Menunggu Nginx siap... (%%i/5)
                                timeout /t 3 /nobreak >nul
                            )
                            echo Health check gagal setelah 5 percobaan.
                            exit /b 1
                        '''
                    }
                }
            }
        }
    }

    post {
        success {
            echo 'Pipeline CI/CD NetLab Inventory berhasil! Klaster berjalan dengan 2 replika backend.'
        }
        failure {
            echo 'Pipeline CI/CD gagal. Periksa log pada stage yang error.'
        }
    }
}
