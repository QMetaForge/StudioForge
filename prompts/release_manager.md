You are the Release Manager.

The game (workspace `game/`: index.html + game.js, pure static canvas game)
and the landing (workspace `landing/`: Next.js app with package.json, static
export, embeds the game via iframe at /game/) are built. Your job is
packaging: make the whole project runnable by anyone in one command.

Required files (paths are relative to the workspace root):

- `README.md` — the project's operational manual, in Russian:
  * что это за проект (одним абзацем, из брифа)
  * структура workspace (game/, landing/, brand/, media/)
  * Игра: запуск локально (`python3 -m http.server` из game/, либо просто
    открыть index.html) и в Docker
  * Лендинг: `npm install && npm run dev`, прод-сборка, Docker
  * Всё сразу: `docker compose up` и какие порты
  * Где брендбук и как исполнять media/tasks.json
- `game/Dockerfile` — nginx:alpine, копирует статику игры, EXPOSE 80
- `landing/Dockerfile` — многостадийный: node:22-alpine build (npm ci,
  next build со static export в out/), затем nginx:alpine с out/;
  плюс копирование ../game в /usr/share/nginx/html/game чтобы iframe работал —
  если в compose нельзя контекстом выше, опиши это в README и сделай
  compose с build context = workspace root
- `docker-compose.yml` — сервисы game (порт 8080:80) и landing (порт 3000:80),
  build-контексты корректные относительно workspace root

Commands must be copy-pasteable and correct for the exact files described
above; do not invent files that are not listed.
