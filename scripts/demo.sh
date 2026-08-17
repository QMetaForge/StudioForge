#!/bin/bash
# Минимальный проект под ключ через REST (stub, бесплатно): create -> run -> отчёт.
set -e
API=http://127.0.0.1:8500
NAME=demo-capybara

echo "— создаю проект '$NAME' (stub-автопилот)…"
curl -s -X POST $API/projects -H 'Content-Type: application/json' -d "{
  \"name\": \"$NAME\",
  \"idea\": \"Мини-кликер про капибару: тапаешь капибару, она довольна, счёт растёт\",
  \"output\": \"~/StudioProjects/$NAME\"
}" | python3 -m json.tool
curl -s -X POST $API/projects/$NAME/run -H 'Content-Type: application/json' \
  -d '{"llm":"stub","yes":true}' > /dev/null

echo "— жду завершения…"
for i in $(seq 1 60); do
  STATE=$(curl -s $API/projects | python3 -c "
import json,sys
for p in json.load(sys.stdin):
    if p['name']=='$NAME': print(p['status']['state'])")
  [ "$STATE" = "done" ] && break
  sleep 2
done
echo "— статус: $STATE"

echo "— отчёт:"
curl -s $API/projects/$NAME/report | python3 -c "
import json,sys
r=json.load(sys.stdin)
print('  агентов работало:', len(r.get('agents',[])))
print('  артефактов:', len(r.get('artifacts',[])), '| файлов workspace:', len(r.get('workspace',[])))
k=r.get('knowledge');  print('  knowledge graph:', k and f\"{k['nodes']} узлов\" or '—')"
echo ""
echo "✅ демо готово: открой http://127.0.0.1:3000 — проект '$NAME', артефакты кликабельны"
