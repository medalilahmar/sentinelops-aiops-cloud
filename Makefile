.PHONY: help build import deploy status logs chaos clean

help:
	@echo "SentinelOps Cloud — Available targets:"
	@echo "  make build     Build demo-app Docker image"
	@echo "  make import    Import image into k3s containerd"
	@echo "  make deploy    Deploy demo-app on k3s"
	@echo "  make status    Show pods in default and monitoring"
	@echo "  make logs      Tail demo-app logs"
	@echo "  make chaos     Trigger all chaos scenarios"
	@echo "  make clean     Delete demo-app deployment"

build:
	cd services/demo-app && docker build -t demo-app:v0.1.0 .

import: build
	docker save demo-app:v0.1.0 | sudo k3s ctr images import -

deploy: import
	kubectl apply -f platform/kind/demo-app.yaml

status:
	kubectl get pods -l app=demo-app
	kubectl get pods -n monitoring

logs:
	kubectl logs -l app=demo-app --tail=50 -f

chaos:
	@echo "Triggering chaos scenarios..."
	@bash chaos/run_all.sh 300 || true

clean:
	kubectl delete -f platform/kind/demo-app.yaml || true