"""
CLIProxyAPI 账号状态检查工具

通过管理API检查所有账号的状态，将失效账号的认证文件移动到"已失效"文件夹。
支持所有账号类型。对 Codex 账号可选通过 api-call 代理进行深度验证。

用法:
    1. 复制本文件为 check.py
    2. 修改下方配置项
    3. python check.py
"""

import json
import os
import shutil
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime

# ============== 配置项 ==============
MANAGEMENT_KEY = "your-management-key"  # 管理API明文密钥（config.yaml 中 secret-key 的值）
PORT = 8317                             # CLIProxyAPI 端口
DRY_RUN = False                         # True: 仅预览不移动; False: 实际移动文件
MAX_RETRIES = 5                         # 网络错误时的最大重试次数
RETRY_DELAY = 3                         # 重试间隔（秒）
CODEX_DEEP_CHECK = True                 # True: 对 Codex 账号额外通过 api-call 代理深度检查
# ====================================

# 项目根目录（check_accounts 的上一级）
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AUTHS_DIR = os.path.join(ROOT_DIR, "auths")
EXPIRED_DIR = os.path.join(ROOT_DIR, "已失效")

API_BASE = f"http://localhost:{PORT}/v0/management"

# Codex 深度检查的目标URL和请求头模板
CODEX_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
CODEX_HEADERS = {
    "Authorization": "Bearer $TOKEN$",
    "Content-Type": "application/json",
    "User-Agent": "codex_cli_rs/0.76.0 (Debian 13.0.0; x86_64) WindowsTerminal",
}

# 明确判定为"账号失效"的错误码
DEACTIVATED_CODES = {"account_deactivated", "invalid_api_key", "user_deactivated"}

# 状态消息中的失效关键词（用于通用检查）
INVALID_KEYWORDS = ["deactivated", "401", "unauthorized", "forbidden", "banned", "disabled", "invalid_api_key"]


def api_request(path, method="GET", data=None):
    """发送管理API请求，返回 (response_dict, error_string)"""
    url = f"{API_BASE}{path}"
    if data is not None:
        req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"), method=method)
        req.add_header("Content-Type", "application/json")
    else:
        req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {MANAGEMENT_KEY}")
    req.add_header("Accept", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return None, f"HTTP {e.code}: {body}"
    except urllib.error.URLError as e:
        return None, f"连接失败: {e.reason}"


def get_auth_files():
    """获取所有账号列表"""
    result, err = api_request("/auth-files")
    if err:
        print(f"[错误] 获取账号列表失败: {err}")
        sys.exit(1)
    return result.get("files", [])


def get_chatgpt_account_id(auth_file):
    """从认证文件信息中提取 ChatGPT Account ID"""
    id_token = auth_file.get("id_token")
    if isinstance(id_token, dict):
        return id_token.get("chatgpt_account_id")
    return None


def check_by_status(acc):
    """通过管理API返回的运行时状态字段检查账号（适用于所有类型）

    返回: ("valid", message) / ("invalid", message) / ("unknown", message)
    """
    unavailable = acc.get("unavailable", False)
    status = acc.get("status", "")
    status_message = acc.get("status_message", "")

    if unavailable:
        return "invalid", status_message or "标记为不可用"

    if status and status != "ready":
        msg_lower = (status_message or "").lower()
        if any(kw in msg_lower for kw in INVALID_KEYWORDS):
            return "invalid", status_message or f"状态: {status}"
        return "unknown", status_message or f"状态: {status}"

    if status == "ready":
        return "valid", "正常"

    return "unknown", "无状态信息"


def check_codex_quota(auth_index, account_id):
    """通过 api-call 代理检查 Codex 账号的真实状态

    返回: ("valid", message) / ("invalid", message) / ("error", message)
    """
    headers = {**CODEX_HEADERS, "Chatgpt-Account-Id": account_id}
    payload = {
        "authIndex": auth_index,
        "method": "GET",
        "url": CODEX_USAGE_URL,
        "header": headers,
    }

    for attempt in range(1, MAX_RETRIES + 1):
        result, err = api_request("/api-call", method="POST", data=payload)

        if err:
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
                continue
            return "error", f"API请求失败(重试{MAX_RETRIES}次): {err}"

        status_code = result.get("status_code", result.get("statusCode", 0))
        body = result.get("body", "")
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except (json.JSONDecodeError, TypeError):
                pass

        if 200 <= status_code < 300:
            return "valid", "正常"

        error_code = ""
        message = ""
        if isinstance(body, dict):
            error = body.get("error", {})
            if isinstance(error, dict):
                message = error.get("message", "")
                error_code = error.get("code", "")

        if error_code in DEACTIVATED_CODES:
            return "invalid", f"{error_code}: {message}"

        if status_code == 401:
            return "invalid", message or "HTTP 401"

        if status_code == 403:
            return "invalid", message or "HTTP 403 Forbidden"

        if status_code == 429:
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY * 2)
                continue
            return "error", "频率限制(429)，请稍后再试"

        if status_code >= 500:
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
                continue
            return "error", f"服务端错误(重试{MAX_RETRIES}次): HTTP {status_code}"

        return "error", message or f"HTTP {status_code}"

    return "error", "未知错误"


def find_auth_file(account_id):
    """根据账号ID查找对应的认证文件"""
    candidates = [f"{account_id}.json", account_id]
    for name in candidates:
        path = os.path.join(AUTHS_DIR, name)
        if os.path.isfile(path):
            return path
    for f in os.listdir(AUTHS_DIR):
        if account_id in f and f.endswith(".json"):
            return os.path.join(AUTHS_DIR, f)
    return None


def move_to_expired(file_path):
    """将文件移动到已失效文件夹"""
    os.makedirs(EXPIRED_DIR, exist_ok=True)
    filename = os.path.basename(file_path)
    dest = os.path.join(EXPIRED_DIR, filename)

    if os.path.exists(dest):
        name, ext = os.path.splitext(filename)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(EXPIRED_DIR, f"{name}_{timestamp}{ext}")

    if DRY_RUN:
        print(f"  [预览] 将移动: {filename} -> 已失效/{os.path.basename(dest)}")
    else:
        shutil.move(file_path, dest)
        print(f"  [移动] {filename} -> 已失效/{os.path.basename(dest)}")
    return True


def main():
    print(f"正在连接 CLIProxyAPI (localhost:{PORT}) ...")
    accounts = get_auth_files()

    # 按类型统计
    type_counts = {}
    for a in accounts:
        provider = a.get("provider", a.get("type", "unknown"))
        type_counts[provider] = type_counts.get(provider, 0) + 1

    type_summary = ", ".join(f"{k}: {v}" for k, v in sorted(type_counts.items()))
    print(f"获取到 {len(accounts)} 个账号 ({type_summary})")
    print()

    valid_count = 0
    invalid_count = 0
    error_count = 0
    moved_count = 0
    skip_count = 0

    total = len(accounts)
    for idx, acc in enumerate(accounts, 1):
        acc_id = acc.get("id", "unknown")
        email = acc.get("email", acc_id)
        provider = acc.get("provider", acc.get("type", "unknown"))
        auth_index = acc.get("auth_index", acc.get("authIndex", ""))
        label = f"[{idx}/{total}]"
        type_tag = f"[{provider}]"

        # 第一步：通用状态检查（适用于所有账号类型）
        status, message = check_by_status(acc)

        # 第二步：对 Codex 账号，如果通用检查通过/不确定且开启了深度检查，则额外验证
        if provider == "codex" and CODEX_DEEP_CHECK and status in ("valid", "unknown"):
            account_id = get_chatgpt_account_id(acc)
            if auth_index and account_id:
                status, message = check_codex_quota(auth_index, account_id)
            elif status == "unknown":
                print(f"{label} {type_tag} [跳过] {email} - 缺少 auth_index 或 account_id")
                skip_count += 1
                continue

        if status == "valid":
            valid_count += 1
            print(f"{label} {type_tag} [有效] {email}")
        elif status == "invalid":
            invalid_count += 1
            print(f"{label} {type_tag} [失效] {email} - {message}")
            auth_file = find_auth_file(acc_id)
            if auth_file:
                if move_to_expired(auth_file):
                    moved_count += 1
            else:
                print(f"  [警告] 未找到对应的认证文件: {acc_id}")
        elif status == "error":
            error_count += 1
            print(f"{label} {type_tag} [网络错误] {email} - {message} (保留不动)")
        else:  # unknown
            skip_count += 1
            print(f"{label} {type_tag} [未确定] {email} - {message} (保留不动)")

    print(f"\n{'='*50}")
    print("检查完成!")
    print(f"  有效账号: {valid_count}")
    print(f"  失效账号: {invalid_count}")
    if error_count:
        print(f"  网络错误(未处理): {error_count}")
    if skip_count:
        print(f"  未确定/跳过: {skip_count}")
    if DRY_RUN:
        print(f"  将移动文件: {moved_count} (预览模式，未实际移动)")
    else:
        print(f"  已移动文件: {moved_count}")


if __name__ == "__main__":
    main()
