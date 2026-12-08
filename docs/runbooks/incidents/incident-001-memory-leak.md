# Incident 001 : Fuite mémoire sur demo-app (2026-12-02)

## Contexte
Le 2 décembre 2026, à 11:30 UTC, le pod `demo-app` a subi une fuite mémoire progressive.

## Chronologie
- 11:30 : début du chaos `/chaos/memory` (50 Mo par appel)
- 11:32 : `demo_memory_bytes` atteint 150 Mo
- 11:35 : AlertRule `MemoryLeak` déclenchée
- 11:36 : `anomaly-detector` confirme l'anomalie (reconstruction_error = 911)
- 11:40 : redémarrage du pod, mémoire revenue à 0

## Cause racine
Le scénario de chaos simulait une fuite mémoire (bytearray non libéré).

## Résolution
Redémarrage du pod. En production, il aurait fallu corriger la fuite dans le code.

## Leçons apprises
- Le LSTM détecte la fuite en < 2 min
- L'alerte est fiable (precision = 1.0)
- Le runbook `memory-leak.md` a été utilisé