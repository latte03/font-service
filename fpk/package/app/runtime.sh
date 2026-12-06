# font-service fnOS 包：路径与运行期环境解析
# 被 cmd/* 与 app/bootstrap.sh 共同 source，避免两处口径漂移。
# 注意：本文件不得用 `set -e`（调用方 source 后还要继续跑）。

FR_APPNAME=font-service

# 应用中心提供的运行时（manifest 里 install_dep_apps=python312）
FR_PY_BIN=${FR_PY_BIN:-/var/apps/python312/target/bin}

# fnOS 安装后 /var/apps/font-service/{target,etc,var,tmp} 是符号链接；
# 个别入口可能没带全 TRIM_* 变量，给兜底值。
: "${TRIM_APPDEST:=/var/apps/${FR_APPNAME}/target}"
: "${TRIM_PKGETC:=/var/apps/${FR_APPNAME}/etc}"
: "${TRIM_PKGVAR:=/var/apps/${FR_APPNAME}/var}"

FR_SRC_DIR="${TRIM_APPDEST}/src"            # 载荷根 = font-service 仓库根（src/ 布局）
FR_VENV_DIR="${TRIM_PKGVAR}/venv"
FR_VENV_PY="${FR_VENV_DIR}/bin/python"
FR_REQ_FILE="${TRIM_APPDEST}/requirements-runtime.txt"
FR_DATA_DIR="${TRIM_PKGVAR}"                # fonts.db/blobs/share/service-url 直接住 @appdata
FR_ENV_FILE="${TRIM_PKGETC}/.env"
FR_LOG="${TRIM_PKGVAR}/info.log"

# 端口唯一事实源：cmd/main 用它启动，ui/config 的桌面入口、manifest 的 service_port 必须与此一致。
# 端口包内固定（桌面入口钉了 9480）：改动要过 app.sh PORT + runtime.sh + ui/config 三处后重新出包。
FR_PORT=${FR_PORT:-9480}

# NAS 出口实测：aliyun 镜像比 pypi 官方快一个量级（zcode2api 口径）；失败回退官方源
FR_PIP_INDEX=${FR_PIP_INDEX:-https://mirrors.aliyun.com/pypi/simple/}

# 应用设置页字段映射（token 走文件不走 env，见 fr_set_token；其余字段加进这张表）
FR_WIZARD_MAP="wizard_browse_roots:FONT_SERVICE_BROWSE_ROOTS"

_fr_get() { eval printf '%s' "\"\${$1:-}\""; }

# 写操作 token：默认由服务首启自动生成在 @appconf/font-service/token；
# 安装向导/设置页填了 wizard_token（非空）则整体轮换（0600，改完需重启进程重新加载）。
fr_set_token() {
  local val="$(_fr_get wizard_token)"
  [ -z "${val}" ] && return 0
  mkdir -p "${TRIM_PKGETC}" 2>/dev/null
  umask 077
  printf '%s\n' "${val}" >"${TRIM_PKGETC}/token"
  chmod 600 "${TRIM_PKGETC}/token" 2>/dev/null || true
  echo "[token] 已轮换写操作 token（$(date '+%Y-%m-%d %H:%M:%S')）" >>"${FR_LOG}"
}

# 把本次注入的非空 wizard_* 值合并写回 .env（空值一律视为"不改"——设置页不回显当前值）
fr_write_env() {
  local pair name val cur tmp
  [ -n "${FR_WIZARD_MAP}" ] || return 0
  tmp="${FR_ENV_FILE}.tmp"
  if [ -f "${FR_ENV_FILE}" ]; then
    cp -f "${FR_ENV_FILE}" "${tmp}"
  else
    mkdir -p "${TRIM_PKGETC}" 2>/dev/null
    : >"${tmp}"
  fi
  for pair in ${FR_WIZARD_MAP}; do
    name="${pair%%:*}"
    val="${pair##*:}"
    cur="$(_fr_get "${name}")"
    [ -z "${cur}" ] && continue
    grep -v "^${val}=" "${tmp}" >"${tmp}.2" 2>/dev/null || cp -f "${tmp}" "${tmp}.2"
    mv -f "${tmp}.2" "${tmp}"
    printf '%s=%s\n' "${val}" "${cur}" >>"${tmp}"
  done
  umask 077
  mv -f "${tmp}" "${FR_ENV_FILE}"
  chmod 600 "${FR_ENV_FILE}" 2>/dev/null || true
}

# 组装运行期环境。路径与端口不接受外部覆盖：改了桌面入口点不开、数据还会落错盘。
fr_apply_env() {
  local pair name val
  if [ -f "${FR_ENV_FILE}" ]; then
    set -a
    . "${FR_ENV_FILE}" 2>/dev/null || true
    set +a
  fi
  for pair in ${FR_WIZARD_MAP}; do
    name="${pair%%:*}"
    val="${pair##*:}"
    if [ -n "$(_fr_get "${name}")" ]; then
      export "${val}=$(_fr_get "${name}")"
    fi
  done

  PATH="${FR_PY_BIN}:${PATH}"
  export PATH

  # 包用户的 /home/font-service 不存在，任何往 $HOME 写的库都会 EACCES（样板实测踩过）
  HOME="${TRIM_PKGVAR}"
  export HOME

  export FONT_SERVICE_PORT="${FR_PORT}"
  export FONT_SERVICE_DATA_DIR="${FR_DATA_DIR}"
  export FONT_SERVICE_ETC_DIR="${TRIM_PKGETC}"
  export FONT_SERVICE_LOG_LEVEL="${FONT_SERVICE_LOG_LEVEL:-INFO}"
  # 统一网关 UDS：进程在此建 socket，系统域 /app/font-service/* 转发进来
  export FONT_SERVICE_GATEWAY_SOCKET="${TRIM_APPDEST}/app.sock"
  # 仓库是 src/ 布局：载荷里 font_service 包在 <仓库根>/src/ 下
  export PYTHONPATH="${FR_SRC_DIR}/src"
  export PYTHONUNBUFFERED=1
}
