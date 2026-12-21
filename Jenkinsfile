// CI on Jenkins for a znectAI project: the checks of .github/workflows/ci.yml's lint and test jobs, for a
// client whose builds run on Jenkins. The platform reads the result (it never starts a build) and
// protects this file: no pipeline agent can change it. Change it by hand, in step with ci.yml and
// znectai.yml. The agent needs uv, Node and Postgres' programs on its PATH.
pipeline {
  agent any
  options {
    timeout(time: 30, unit: 'MINUTES')
    disableConcurrentBuilds(abortPrevious: true)
    buildDiscarder(logRotator(numToKeepStr: '20'))
  }
  environment {
    // A throwaway database for the tests: trust authentication, so no password exists to leak.
    TEST_DATABASE_URL = 'postgresql+psycopg://postgres@localhost:5432/app_test'
  }
  stages {
    stage('Setup') {
      steps {
        sh '''
          uv venv --quiet --python 3.12 .venv
          if [ -f requirements-dev.txt ]; then uv pip install --quiet --python .venv -r requirements-dev.txt; fi
          uv pip install --quiet --python .venv pyyaml jsonschema ruff
        '''
      }
    }
    stage('Lint') {
      steps {
        sh '''
          . .venv/bin/activate
          python -m tools.spec_check
          if [ -f pyproject.toml ]; then ruff check . && ruff format --check .; else echo "no Python code yet"; fi
          if [ -f .importlinter ]; then lint-imports; else echo "no layering contracts yet"; fi
          if [ -f web/package.json ]; then
            (cd web && npm ci --no-audit --no-fund && npm run lint --if-present && npx tsc --noEmit)
          fi
        '''
      }
    }
    stage('Test') {
      steps {
        sh '''
          . .venv/bin/activate
          rm -rf "$WORKSPACE_TMP/pg" test-results && mkdir -p "$WORKSPACE_TMP" test-results
          initdb --auth=trust --username=postgres -D "$WORKSPACE_TMP/pg" > /dev/null
          pg_ctl -D "$WORKSPACE_TMP/pg" -o "-p 5432 -k /tmp -c listen_addresses=localhost" -w start > /dev/null
          createdb -h localhost -U postgres app_test
          if [ -d tests ]; then pytest -q --junitxml=test-results/pytest.xml; else echo "no tests yet"; fi
          if [ -f web/package.json ]; then
            (cd web && npx vitest run --reporter=default --reporter=junit --outputFile.junit=../test-results/vitest.xml)
          fi
        '''
      }
    }
  }
  post {
    always {
      sh 'pg_ctl -D "$WORKSPACE_TMP/pg" -m immediate stop > /dev/null 2>&1 || true'
      junit allowEmptyResults: true, testResults: 'test-results/*.xml'
    }
  }
}
