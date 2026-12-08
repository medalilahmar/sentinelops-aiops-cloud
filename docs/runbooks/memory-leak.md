# Runbook : Fuite mémoire sur demo-app

## Symptômes
- `demo_memory_bytes` augmente de façon monotone (> 100 Mo)
- `container_mem_bytes` suit la même tendance
- Le pod peut être OOMKilled si la limite (512 Mi) est atteinte

## Cause probable
- Fuite dans le code (objets non libérés)
- Cache non borné
- Scénario de chaos `/chaos/memory` (50 Mo par appel)

## Diagnostic
1. Vérifier `demo_memory_bytes` dans Prometheus
2. Vérifier les logs : `kubectl logs -l app=demo-app | grep -i memory`
3. Vérifier `kubectl describe pod -l app=demo-app | grep -i oom`

## Résolution
- Court terme : `kubectl rollout restart deployment/demo-app`
- Long terme : corriger la fuite dans le code, ajouter une limite mémoire

## Prévention
- AlertRule `MemoryLeak` (seuil 100 Mo pendant 2 min)
- Ré-entraînement du LSTM avec les nouvelles données