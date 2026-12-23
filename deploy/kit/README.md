# DevFlow 单机部署手册

先看适用范围。一个实例服务一个团队，使用本地 SQLite 数据目录。不要让多个进程共用同一个目录，也不要把数据库放到网络盘。已有 Docker 实例请继续沿用原维护流程，本工具只管理自己新建的源码实例。

## 第一次安装

准备普通用户、Python 3.10 以上、Git、uv、Node.js 22.12 以上和 npm。需要能下载 GitHub、Python 和 npm 依赖。建议在专用账户下操作，至少留出 2 GiB 可用空间用于检查，实际还要预留构建、附件及历史副本空间。脚本用 uv 安装 Python 3.13 环境。

进入解压目录。先改下方的邮箱，再执行。密码由管理员本人输入，至少 12 位，保管好。首次安装默认使用公开源码提交 cdde322b93358a9c4a304ba4de414bf20771900f。

```bash
python3 devflow.py doctor
python3 devflow.py install --email admin@example.org
python3 devflow.py start
```

安装命令完成构建、迁移、创建管理员和试启动，然后停止检查实例。最后一条在前台运行，按 Ctrl+C 正常停止。在另一终端进入同一目录运行 `python3 devflow.py check`，浏览器打开 http://127.0.0.1:8000 。用初始邮箱登录。默认关闭演示数据。登录后先建团队和项目，再邀请成员。

端口冲突时可给 doctor 和 install 都添加 `--port 18000`，后续自动读取。默认实例目录为 `~/devflow-instance`。如需更改，每条命令都指定同一 `--root`，使用当前账号独占的空目录，权限 700。不直接使用已有生产目录。运行日志在实例目录的 server.log，current.json 记录实际版本和数据目录编号。不要手动改编号。

## 给同事开放访问

在服务器安装时给 install 增加 `--url https://tasks.example.org` 并换成自己的域名。域名解析到该服务器，预先确认网络和证书条件。应用仍然只监听回环地址。以 Caddy 为例，在同一主机将随包 Caddyfile 中的站点名和端口改为实际值。已有配置请合并站点，保留原站点和副本。用 `caddy validate --config /etc/caddy/Caddyfile` 核对后由管理员重载。公网自动签发需满足证书验证条件。内网使用单位认可的证书。用实际域名访问 /health/ready 和登录页，核对证书、登录、退出和附件上传。

## 让服务随 Linux 启动

示例适用于 systemd，默认账户 devflow，主目录 /home/devflow，解压目录 /home/devflow/kit。检查 devflow.service 的 PATH 是否包含该账户的 node、npm 和 uv，核对 python3 路径。先停止前台进程。以下命令由主机管理员按现场情况执行，先确认没有同名服务。

```bash
sudo install -m 644 devflow.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now devflow.service
sudo systemctl status devflow.service
python3 devflow.py check
```

## 备份及恢复演练

以下操作均在停服后以部署账号执行。先停定时器，再用 Ctrl+C 或请管理员执行 `sudo systemctl stop devflow.service`。备份期间不要修改数据。记录备份编号，另存一份到权限受控的独立存储。备份含数据库、附件、历史数据和机密配置，请勿上传给售后。

```bash
python3 devflow.py backup
python3 devflow.py restore --copy 20260101-030000-12345678 --confirm
python3 devflow.py start
```

上面的编号只是示例。恢复使用备份对应的本机程序版本，先校验文件，再保留当前状态，切换到恢复副本。恢复后对照一个已知任务和附件。保留整个实例和构建依赖，单独的 copies 目录不能直接在新机器启动。不要自行删去 releases 下旧版程序。定期检查磁盘空间，工具不会自动删除历史版本。

需要每天本地时间 03:30 自动做停机备份时，先约定停机窗口。用管理员账号安装下列文件。手动试跑备份服务后检查运行状态和新备份编号。若不能停机，用应用内“运行与备份”功能，恢复方式见项目文档，两种备份格式不可混用。

```bash
sudo install -d -m 755 /opt/devflow-ops
sudo install -m 700 backup.sh /opt/devflow-ops/
sudo install -m 644 devflow-backup.service devflow-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start devflow-backup.service
sudo journalctl -u devflow-backup.service -n 12
sudo systemctl enable --now devflow-backup.timer
```

## 版本升级与回滚

先在独立测试机检查目标提交，通知成员停写，停用定时器并停服。将下方变量设为核准的 40 位提交号。

```bash
python3 devflow.py upgrade --ref "$REV" --confirm
```

升级在新目录构建和迁移，通过健康检查后切换。检查失败时原指针不变。重启后核对旧任务、附件、登录和新建任务。决定退回时先停服再执行 `python3 devflow.py rollback --confirm`，重启核对。回滚同时切换代码和数据，升级后的新写入不会出现在旧版中，需另行核对。维护结束恢复原服务和定时器。

## 排查

- 安装失败时检查磁盘、下载源、完整提交号、Node 版本和端口。不要改用演示命令承载正式数据。
- 显示运行中时，先查 systemd 或前台进程，不要删除锁文件。
- 代理返回 502 时先从本机运行 check，核查后端监听端口，再检查反代。
- 登录失败先检查访问的地址和账号。重复 install 不会重置密码。
- 校验失败时保留原副本，改用另外一个已核实编号，切勿修改清单强行通过。

[源码与许可证](https://github.com/OtakuLoveTravel/DevFlow) · [项目维护说明](https://github.com/OtakuLoveTravel/DevFlow/blob/cdde322b93358a9c4a304ba4de414bf20771900f/docs/getting-started.md)
