SHELL := /bin/bash
.DEFAULT_GOAL := help

TAG ?= dev
REGISTRY ?= minibricks
TEST_PG := mb-test-pg

.PHONY: help images images-torch images-terraform push kind-up kind-e2e kind-down up demo e2e down clean logs ps ui-dev test test-api test-agent test-cli test-ui

help: ## List the targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z0-9_-]+:.*##/ {printf "  \033[36m%-17s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# --- local stack ---------------------------------------------------------------------------------
images: ## Build the platform images and the base environments (tag :dev)
	docker compose build
	docker build -t $(REGISTRY)/agent:$(TAG) agent
	docker build -t $(REGISTRY)/py311-sklearn:$(TAG) -f images/py311-sklearn/Dockerfile images
	docker build -t $(REGISTRY)/serving:$(TAG) -f images/serving/Dockerfile images
	docker build -t $(REGISTRY)/monitor:$(TAG) -f images/monitor/Dockerfile images

images-torch: ## Build the PyTorch (CPU) base environment as well
	docker build -t $(REGISTRY)/py311-torch-cpu:$(TAG) --build-arg BASE_IMAGE=$(REGISTRY)/py311-sklearn:$(TAG) \
		-f images/py311-torch-cpu/Dockerfile images

images-terraform: ## Build the Terraform runner (EC2 machines; Kubernetes only)
	docker build -t $(REGISTRY)/terraform-runner:$(TAG) -f images/terraform-runner/Dockerfile .

# --- AWS -----------------------------------------------------------------------------------------
AWS_REGION ?= us-east-1

push: ## Build every image for linux/amd64 (EKS workers) and push it: make push REGISTRY=<ecr prefix> TAG=<tag>
	@case "$(REGISTRY)" in *.amazonaws.com/*) ;; *) echo "REGISTRY must be the ECR prefix (bootstrap output image_registry)"; exit 2;; esac
	aws ecr get-login-password --region $(AWS_REGION) | docker login --username AWS --password-stdin $(firstword $(subst /, ,$(REGISTRY)))
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/api:$(TAG) api
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/ui:$(TAG) ui
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/agent:$(TAG) agent
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/mlflow:$(TAG) images/mlflow
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/serving:$(TAG) -f images/serving/Dockerfile images
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/monitor:$(TAG) -f images/monitor/Dockerfile images
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/py311-sklearn:$(TAG) -f images/py311-sklearn/Dockerfile images
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/py311-torch-cpu:$(TAG) \
		--build-arg BASE_IMAGE=$(REGISTRY)/py311-sklearn:$(TAG) -f images/py311-torch-cpu/Dockerfile images
	docker buildx build --platform linux/amd64 --push -t $(REGISTRY)/terraform-runner:$(TAG) \
		-f images/terraform-runner/Dockerfile .

# --- Kubernetes (kind) ----------------------------------------------------------------------------
kind-up: ## Install the Helm chart on a local kind cluster (http://localhost:8090)
	deploy/kind/up.sh

kind-e2e: ## Run the lifecycle check on the kind cluster, on serverless compute
	python3 deploy/local/demo.py --url http://localhost:8090 --no-machine
	python3 deploy/local/e2e.py --url http://localhost:8090 --serverless small

kind-down: ## Delete the kind cluster
	kind delete cluster --name minibricks

up: ## Start the stack on http://localhost:8080
	docker compose up -d --wait

demo: up ## Seed a demo user, project and dataset; register this computer as a machine
	python3 deploy/local/demo.py

e2e: ## Train, register, promote, deploy, predict and roll back against the running stack
	python3 deploy/local/e2e.py

down: ## Stop the stack, the local agent and the containers it started
	-@docker rm -f minibricks-agent >/dev/null 2>&1
	-@docker ps -aq --filter label=io.minibricks.managed=1 | xargs -r docker rm -f >/dev/null
	docker compose down

clean: down ## Stop everything and delete the data volumes
	docker compose down -v
	-@docker volume rm minibricks-agent >/dev/null 2>&1

logs: ## Follow the platform logs
	docker compose logs -f api gateway mlflow

ps: ## Show the stack and the agent's containers
	@docker compose ps
	@docker ps --filter label=io.minibricks.managed=1 --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'

ui-dev: ## Run the UI dev server (hot reload) against the running stack
	cd ui && MB_API_URL=http://localhost:8080 npm run dev

# --- tests ---------------------------------------------------------------------------------------
test: test-api test-agent test-cli test-images test-ui ## Run every test suite and linter (not e2e)

test-api: ## API: ruff and pytest against a throwaway Postgres
	@docker start $(TEST_PG) >/dev/null 2>&1 || docker run -d --name $(TEST_PG) -p 55432:5432 \
		-e POSTGRES_USER=minibricks -e POSTGRES_PASSWORD=minibricks -e POSTGRES_DB=minibricks_test postgres:16-alpine >/dev/null
	@until docker exec $(TEST_PG) pg_isready -U minibricks -d minibricks_test >/dev/null 2>&1; do sleep 1; done
	cd api && uv run ruff check app tests && uv run ruff format --check app tests && uv run pytest -q

test-agent: ## Agent: ruff and pytest
	cd agent && uv run ruff check . && uv run pytest -q

test-cli: ## CLI: ruff and pytest
	cd cli && uv run ruff check . && uv run pytest -q

test-images: ## Scripts baked into the images (serving wrapper, mb-run, drift job): ruff and pytest
	cd images && uv run ruff check . && uv run ruff format --check . && uv run pytest -q

test-e2e: ## End to end against a running MiniBricks: make test-e2e URL=http://localhost:8090
	@test -n "$(URL)" || { echo "usage: make test-e2e URL=<MiniBricks URL>"; exit 2; }
	cd tests/e2e && MB_E2E_URL=$(URL) uv run pytest -v --durations=0

test-ui: ## UI: type-check, lint and production build
	cd ui && npm run lint && npm run build
