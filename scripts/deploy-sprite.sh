#!/bin/sh
# Deploy SpriteMedic demo UI onto a Fly Sprite and print its public URL.
# Usage: ./scripts/deploy-sprite.sh <org> [sprite-name]
set -eu
ORG="${1:?usage: deploy-sprite.sh <org> [sprite-name]}"
NAME="${2:-spritemedic}"
fly sprites create "$NAME" -o "$ORG" || true
fly sprites exec -o "$ORG" "$NAME" -- sh -c '
  set -eu
  [ -d SpriteMedic ] || git clone https://github.com/wadezigh96/SpriteMedic
  cd SpriteMedic && git pull --ff-only
  python3 -m unittest discover -s tests
'
echo "Register an http service on port 8080 running:"
echo "  python3 -m spritemedic serve"
echo "Then make the Sprite URL public in the dashboard and submit that URL"
echo "as the demo link. Add OpenRouter + Box connectors to this Sprite in"
echo "the dashboard (Connectors) so keys stay off-Sprite."
fly sprites url -o "$ORG" "$NAME" || true
