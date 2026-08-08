---
name: flowtest
description: Restart the API server and run the full 1688 listing pipeline test
---
1. Kill any stale process on the API port: `lsof -ti:4060 | xargs -r kill -9`
2. Start the server: `nohup python3 -m auto_listing.app serve > server.log 2>&1 &`, then wait for the ready log line in `server.log`
3. Confirm it's listening: `lsof -i :4060 -sTCP:LISTEN`
4. Run `scripts/full_flow_test.sh` in the foreground so submission and polling output is visible (never backgrounded/silent)
5. If a step fails, report the raw response body (bizCode/bizMsg or status) before proposing a fix
6. Retry once on 503 / ConnectError before treating it as a bug
7. If a "working" fix looks like it failed, check for a stale server process on port 4060 before forming a new hypothesis

Always reply in 简体中文.
