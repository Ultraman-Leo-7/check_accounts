# CLIProxyAPI 账号状态检查工具

自动检查 [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) 中所有账号的状态，将失效账号的认证文件移动到指定文件夹，方便批量管理。

## 功能

- **支持所有账号类型**：通过管理 API 返回的运行时状态字段（`status`、`unavailable`、`status_message`）检查所有类型的账号
- **Codex 深度检查**：对 Codex 类型账号可选通过 `api-call` 代理接口向 OpenAI 发起真实请求，验证账号是否被停用
- 自动将失效账号的认证文件从 `auths/` 移动到 `已失效/` 文件夹
- 支持预览模式（dry run），可先查看结果再决定是否执行

## 检查方式说明

### 通用检查（所有账号类型）

通过管理 API 的 `/auth-files` 接口获取运行时状态，根据以下字段判断：

| 字段 | 判定规则 |
|------|----------|
| `unavailable == true` | 失效 |
| `status != "ready"` 且 `status_message` 含失效关键词 | 失效 |
| `status == "ready"` | 有效 |

失效关键词包括：`deactivated`、`401`、`unauthorized`、`forbidden`、`banned`、`disabled`、`invalid_api_key`

### Codex 深度检查（可选）

对 Codex 账号，在通用检查的基础上，通过 `api-call` 代理接口向 `chatgpt.com` 发起真实的额度查询请求，根据 HTTP 状态码和错误码精确判定账号状态。可通过 `CODEX_DEEP_CHECK` 配置项开关。

## 前置条件

- Python 3.6+（无需安装第三方依赖）
- CLIProxyAPI 正在运行且管理 API 已启用

## 目录结构

本工具需要放置在 CLIProxyAPI 根目录下：

```
CLIProxyAPI/
├── auths/                  # 账号认证文件目录
├── 已失效/                  # 失效账号文件将被移动到这里（自动创建）
├── check_accounts/         # 本工具
│   ├── check.example.py    # 示例配置（无隐私信息，上传到 Git）
│   ├── check.py            # 实际使用的脚本（已被 .gitignore 忽略）
│   ├── .gitignore
│   └── README.md
├── config.yaml
└── cli-proxy-api.exe
```

## 使用方法

### 1. 创建配置

```bash
cp check.example.py check.py
```

### 2. 修改配置

编辑 `check.py` 顶部的配置项：

```python
MANAGEMENT_KEY = "your-management-key"  # 管理API明文密钥（config.yaml 中 secret-key 的值）
PORT = 8317                             # CLIProxyAPI 端口
DRY_RUN = False                         # True: 仅预览不移动; False: 实际移动文件
CODEX_DEEP_CHECK = True                 # True: 对 Codex 账号额外深度检查
```

### 3. 运行

```bash
python check.py
```

### 4. 输出示例

```
正在连接 CLIProxyAPI (localhost:8317) ...
获取到 50 个账号 (codex: 30, openai: 15, claude: 5)

[1/50] [codex] [有效] user1@example.com
[2/50] [codex] [失效] user2@example.com - account_deactivated: Your account has been deactivated
  [移动] user2@example.com.json -> 已失效/user2@example.com.json
[3/50] [openai] [有效] user3@example.com
[4/50] [claude] [失效] user4@example.com - 标记为不可用
  [移动] user4@example.com.json -> 已失效/user4@example.com.json

==================================================
检查完成!
  有效账号: 35
  失效账号: 10
  未确定/跳过: 5
  已移动文件: 10
```

建议首次使用时先将 `DRY_RUN` 设为 `True` 预览结果，确认无误后再改为 `False` 正式执行。

## 原理

本工具调用 CLIProxyAPI 的管理 API 接口：

```
GET http://localhost:{PORT}/v0/management/auth-files
Authorization: Bearer {MANAGEMENT_KEY}
```

该接口返回所有账号的运行时状态信息。对于 Codex 账号，还可通过 `/v0/management/api-call` 代理接口发起真实请求进行深度验证。

详见 [CLIProxyAPI 管理 API 文档](https://help.router-for.me/cn/management/api)。

## License

MIT
