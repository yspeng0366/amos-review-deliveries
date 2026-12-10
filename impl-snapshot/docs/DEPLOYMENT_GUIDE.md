# AMOS / Relay Hub 部署手册（Ubuntu + Docker Compose）

> **入口变更提示：** 本文其余公网 DNS、80/443、HTTPS 证书及旧 `infra/docker-compose.yml`
> 步骤是历史方案，不适用于当前 AMOS VPS 部署。当前采用方案 C：只允许 Caddy
> 绑定 VPS `127.0.0.1:8080`，客户端通过 SSH 本地转发访问；不要开放 AMOS 的公网
> 80/443，也不要按本文要求配置 `PUBLIC_DOMAIN`。请以仓库根目录 `docker-compose.yml`
> 和 `docs/deployment.md` 为准。

## 0. 先回答：是不是直接发给 Muse？

**是，但不要只发一句“帮我部署这个”。** 正确做法是：
1. 把整个 `AMOS_Final_Deployment_Kit.zip` 上传到 Muse 能读取的项目/工作区。
2. 把 `prompts/MUSE_IMPLEMENTATION_BRIEF.md` 全文发给 Muse。
3. 第一轮要求它只做仓库审阅、实施计划、风险清单和文件清单，不要直接碰生产服务器。
4. 你确认计划后，再让它实现 MVP 和跑测试。
5. 应用代码与测试完成后，再按本手册部署到 VPS。
6. 真实账号授权、域名 DNS、付款、外发、发布等操作由你确认。

如果 Muse 没有文件系统/终端/代码仓库工具，它只能生成代码和命令，不能替你真正部署；此时你需要在自己的电脑或服务器执行命令。

## 1. 推荐部署拓扑

首期建议一台 Ubuntu 24.04 LTS VPS（也可用 Ubuntu 22.04）：
- 2 vCPU / 4 GB RAM 起步；个人低频测试可 1 vCPU / 2 GB，但不建议同时跑多个 Worker。
- 40 GB SSD 起步；文件多时对象存储另算。
- 一个你控制的域名，例如 `mesh.example.com`。
- 公网只开放 TCP 80/443；SSH 仅限你的固定 IP 或 VPN。
- 不需要让 Cue、Today、Hark、小豆等云端 Agent 加入 Tailscale。
- 自有电脑/本地 CLI Worker 通过出站 HTTPS 连接 Hub。

生产前先用测试域名/测试账号。不要把 API Key、Cookie、OAuth Secret 或 SSH 私钥发给 Muse 的普通对话。

## 2. 准备条件

你需要：
- 一台有 sudo 权限的 Ubuntu VPS
- 一个域名的 DNS 管理权
- Docker Engine + Docker Compose Plugin
- Git 仓库（建议私有）
- 一个管理员初始密码/随机 Token
- 首批一个官方 API 凭证或 MCP 连接；没有也可先用模拟 Agent 做本地测试

## 3. DNS 与防火墙

1. 在域名 DNS 添加 `A` 记录：`mesh.example.com -> VPS 公网 IPv4`。
2. 若有 IPv6，确认 `AAAA` 指向正确服务器；否则先不要发布错误 AAAA。
3. 云厂商安全组只开放：
   - `80/tcp`：Caddy HTTP challenge / HTTPS redirect
   - `443/tcp`：HTTPS
   - `22/tcp`：SSH，仅限你的管理 IP（不要对全网开放，除非没有别的办法）
4. 不对公网开放 PostgreSQL `5432`、Redis `6379`、MinIO 管理端口 `9001`。

## 4. 服务器初始化

以 Ubuntu 为例，先更新系统：
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y ca-certificates curl git ufw
```
启用防火墙（把下面的管理 IP 换成你自己的固定 IP）：
```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow from YOUR_ADMIN_IP to any port 22 proto tcp
sudo ufw enable
sudo ufw status verbose
```
安装 Docker 时使用 Docker 官方文档对应 Ubuntu 版本的 Engine 与 Compose Plugin 安装步骤；不要从来历不明的脚本安装。确认：
```bash
docker --version
docker compose version
```

## 5. 上传实施包并建立项目目录

把 ZIP 上传到服务器或你的开发电脑：
```bash
mkdir -p ~/amos
cd ~/amos
unzip AMOS_Final_Deployment_Kit.zip -d .
```
建议 Git 初始化并把密钥文件排除：
```bash
git init
printf '.env\n.env.*\n!.env.example\nsecrets/\n' >> .gitignore
```
把 `infra/` 里的文件放到项目根目录的 `infra/`。生产环境建议将 `infra/docker-compose.yml`、`.env.example`、`Caddyfile` 作为基础设施目录保留。

## 6. 配置环境变量

复制模板：
```bash
cp infra/.env.example infra/.env
chmod 600 infra/.env
```
编辑 `infra/.env`，至少修改：
- `POSTGRES_PASSWORD`：强随机密码
- `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`：强随机值
- `PUBLIC_DOMAIN`：你的真实域名
- `APP_ORIGIN`：例如 `https://mesh.example.com`

生成强随机密码示例：
```bash
openssl rand -base64 36
```
不要把 `.env` 提交到 Git 或贴到聊天里。应用级 `ADMIN_BOOTSTRAP_TOKEN` 应在应用代码实现时单独生成并通过 Secret 管理。

## 7. 启动基础设施（不是完整应用）

```bash
cd ~/amos/infra
docker compose up -d
docker compose ps
docker compose logs -f postgres redis minio
```
这一步只启动 PostgreSQL、Redis、MinIO（对象存储）和 Caddy（HTTPS 反向代理）。**此时网页应用还没有完成，域名返回 502/空站是正常的**，因为 API/前端需要 Muse 按实施任务书开发后再加入 Compose。

检查健康状态：
```bash
docker compose ps
docker exec amos-postgres pg_isready -U amos
docker exec amos-redis redis-cli ping
```
MinIO Console 默认只应在服务器本机或 VPN 内访问，不要把管理端口直接暴露公网。

## 8. 让 Muse 实现应用代码

在 Muse 项目里上传本包并发送 `MUSE_IMPLEMENTATION_BRIEF.md`。要求它：
- 创建 `app/api`、`app/worker`、`app/adapters`、`app/policy`、`app/tests`
- 完成 DB migration、Task API、Agent Registry、Lease/Fencing、Webhook 验签、审批、Artifact、审计和最小控制台
- 提供 `Dockerfile`、`docker-compose.app.yml`、健康检查和回滚说明
- 不得把示例凭证写进源码
- 先完成测试，不要直接部署到生产

Muse 交付后，你需要审查 diff、配置和测试报告，再把应用服务加入 Compose。不要让它仅凭静态代码“自评通过”。

## 9. 首批连接器上线顺序

建议按风险由低到高：
1. `manual_handoff_adapter`：不需厂商 API，先验证任务卡、回填结果和证据链。
2. `local_outbound_worker`：在你自己的电脑/测试 VM 上运行，验证出站 TLS、租约、心跳、结果回传。
3. 一个官方 REST API Agent：只使用官方公开 API 和你有权限的测试账号。
4. 一个 MCP Server：先只读工具，再逐步开放写入。
5. Cue / Today / Hark / 小豆：分别做 capability probe，逐个确认产品、账号/套餐、授权范围、官方接口和服务条款。没有可验证接口时保持人工接力。

不要一开始就让 Agent 自动发邮件、公开发布、删除文件、付费或修改生产资源。

## 10. 上线验收清单

- [ ] TLS 证书有效，HTTP 自动跳转 HTTPS
- [ ] PostgreSQL 与 Redis 仅内网可达
- [ ] 管理员账号启用 MFA（若应用支持）
- [ ] Agent Token 独立、可吊销、只显示一次
- [ ] Agent A 不能读取 Agent B 的任务/附件
- [ ] 重复提交相同幂等键不会重复执行
- [ ] Worker 断线后 lease 过期并安全重派
- [ ] 旧 Worker 的迟到回报被 fencing token 拒绝
- [ ] Webhook 验签、去重、重放防护测试通过
- [ ] 高风险动作未审批不能执行
- [ ] Artifact 哈希校验失败不能标记成功
- [ ] 备份已配置并完成一次恢复演练
- [ ] 日志不含 API Key、Cookie、Token 或个人敏感内容
- [ ] Cue/Today/Hark/小豆各自有真实能力卡，不虚标自动接入

## 11. 备份、升级与回滚

- 每日 PostgreSQL 逻辑备份；备份加密并复制到另一位置。
- Artifact 对象存储启用版本/备份策略；定期检查哈希。
- 升级前做数据库备份；应用镜像固定版本标签，不使用 `latest`。
- 先在 staging 部署并跑迁移/回归测试，再升级生产。
- 回滚流程必须包含应用镜像回退和数据库兼容性判断；破坏性迁移要采用 expand/contract。
- 每季度做一次恢复演练。没有成功恢复过的备份不算可靠备份。

## 12. 常见问题

**Q：我是不是只要把文件发给 Muse，它就会自动完成全部部署？**  
A：不一定。Muse 必须有可用的项目文件、终端/代码执行和服务器访问能力。最安全做法是先让它开发并测试，再由你批准部署。它不能凭空获得 VPS、DNS 或第三方 Agent 的授权。

**Q：Cue、Today、Hark、小豆是不是会自动接入？**  
A：不会。先逐产品核实官方接口和授权。没有公开 API/MCP/A2A 时先用人工接力，不能保证所有产品全自动。

**Q：Tailscale 还要不要？**  
A：不是必需。只给自有设备/私有资源作为可选管理网络；云端 SaaS 默认通过官方接口或出站 HTTPS Worker 接入。

**Q：能不能先把 API Key 发给 Muse？**  
A：不要发在普通聊天里。先让 Muse 生成 `.env.example` 和 Secret 引用方案，再由你在服务器 Secret Store 或权限受限的环境文件中配置。
