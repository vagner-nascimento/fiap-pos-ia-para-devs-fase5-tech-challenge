#!/bin/sh
set -e

if docker compose version >/dev/null 2>&1; then
    docker compose -f docker-compose.yaml up -d --build
else
    docker-compose -f docker-compose.yaml up -d --build
fi
