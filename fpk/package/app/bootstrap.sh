#!/bin/bash
# font-service fnOS 包运行时准备（幂等，可反复执行）
# 由 cmd/install_callback、cmd/upgrade_callback 调用，也可手工重跑。
# 只有 Python venv 一件必需事：token/fonts.db/blob 都由服务自身在启动时生成。

FR_HOME="$(cd "$(dirname "$0")" && pwd)"
. "${FR_HOME}/runtime.sh"

say() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') [bootstrap] $1" >>"${FR_LOG}"
  echo "[bootstrap] $1"
}

export PATH="${FR_PY_BIN}:${PATH}"
export HOME="${TRIM_PKGVAR}"
export PIP_CACHE_DIR="${TRIM_PKGVAR}/.pip-cache"
mkdir -p "${TRIM_PKGVAR}" "${PIP_CACHE_DIR}" 2>/dev/null || { say "无法创建 ${TRIM_PKGVAR}"; exit 1; }
say "APPDEST=${TRIM_APPDEST} PKGVAR=${TRIM_PKGVAR}"

if [ ! -x "${FR_PY_BIN}/python3" ]; then
  say "缺运行时：${FR_PY_BIN}/python3 不可执行。请先在应用中心安装 Python 3.12（python312）后重装"
  exit 1
fi

# venv 绑在 python312 上：运行时换大版本后 venv 就废了，先试跑解释器再决定建不建
if [ -x "${FR_VENV_PY}" ] && ! "${FR_VENV_PY}" -c 'import sys' >>"${FR_LOG}" 2>&1; then
  say "venv 解释器已失效（python312 可能换了大版本），整个重建"
  rm -rf "${FR_VENV_DIR}"
fi

if [ ! -x "${FR_VENV_PY}" ]; then
  say "创建虚拟环境 ${FR_VENV_DIR}"
  "${FR_PY_BIN}/python3" -m venv "${FR_VENV_DIR}" >>"${FR_LOG}" 2>&1 || {
    say "venv 创建失败"
    exit 1
  }
fi

# 上一步装完依赖后我们会卸掉 pip 瘦身；升级/重装重跑 bootstrap 时 venv 还在但没有 pip，
# 这里先确保 pip 可用（ensurepip 用系统自带的 ensurepip 轮子，不联网）。
if ! "${FR_VENV_PY}" -m pip --version >>"${FR_LOG}" 2>&1; then
  say "venv 内无 pip（上次已瘦身），用 ensurepip 恢复"
  "${FR_VENV_PY}" -m ensurepip --default-pip >>"${FR_LOG}" 2>&1 || {
    say "pip 恢复失败，整个重建 venv"
    rm -rf "${FR_VENV_DIR}"
    "${FR_PY_BIN}/python3" -m venv "${FR_VENV_DIR}" >>"${FR_LOG}" 2>&1 || { say "venv 创建失败"; exit 1; }
  }
fi

say "安装 Python 依赖 index=${FR_PIP_INDEX}"
if ! "${FR_VENV_PY}" -m pip install --index-url "${FR_PIP_INDEX}" -r "${FR_REQ_FILE}" >>"${FR_LOG}" 2>&1; then
  say "主镜像失败，回退默认源重试"
  "${FR_VENV_PY}" -m pip install -r "${FR_REQ_FILE}" >>"${FR_LOG}" 2>&1 || {
    say "Python 依赖安装失败（检查 NAS 外网）"
    exit 1
  }
fi
say "Python 依赖就绪：$("${FR_VENV_PY}" -c 'import fastapi,uvicorn,fontTools;print("fastapi",fastapi.__version__,"fontTools",fontTools.version)' 2>/dev/null || echo unknown)"

# 瘦身：pip 本体（~16MB）与下载缓存在运行期毫无用处，装完即弃。
# 下次 bootstrap（升级/重装）会在上面用 ensurepip 恢复 pip，不联网。
if "${FR_VENV_PY}" -m pip --version >/dev/null 2>&1; then
  "${FR_VENV_PY}" -m pip uninstall -y pip setuptools wheel >>"${FR_LOG}" 2>&1 || true
  rm -rf "${PIP_CACHE_DIR}" 2>/dev/null || true
  say "已清理 pip/setuptools/wheel 与下载缓存（运行期不需要）"
fi

# 安装向导填了 token 就先落盘（服务首启读到它就不再随机生成；留空 = 自动生成）；
# 其余向导字段（wizard_browse_roots 等）也一并合并写 .env——升级重装时 FR_WIZARD_MAP 口径统一
fr_set_token
fr_write_env
