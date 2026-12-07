#!/bin/bash
set -e

if [ -z "${REVIT_HOST}" ] || [ -z "${REVIT_TOKEN}" ]; then
    echo "错误: 必须设置 REVIT_HOST 与 REVIT_TOKEN 环境变量"
    exit 1
fi

exec python -m src.McpServer.server "$@"
