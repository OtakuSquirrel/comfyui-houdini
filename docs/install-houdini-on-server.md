# 在 Linux 服务器上安装 Houdini（命令行 / 无图形界面）

本文档指导在**没有图形桌面的 Linux 服务器**上，通过命令行安装 Houdini 并连接公司 license 服务器。

- 适用系统：Ubuntu 20.04（其他发行版流程类似）
- 关键点：服务器没有图形界面，**不能用 GUI 的 Houdini Launcher**，改用命令行工具 `houdini_installer`
- 本文以 Houdini `21.0.729` 为例，实际安装时用你需要的版本号替换

---

## 前置准备

1. 一个可用的 **SideFX 账号**（用于命令行下载安装包，仅下载时需要，与运行时的 license 无关）
2. 已经能 SSH 登录到目标服务器
3. 从 SideFX 官网下载好 **`install_houdini_launcher.sh`**（Houdini for Linux launcher 安装脚本）到你的本地电脑
   - 下载页：https://www.sidefx.com/download/download-houdini/ （需登录）

服务器安装Houdini指南
https://www.sidefx.com/docs/houdini/licensing/script_houdini_installations.html#scripting-launcher-installations

---

## 步骤 1：用 scp 把 launcher 安装脚本上传到服务器

在**本地电脑**的终端执行（不是服务器上）：

```bash
scp -P <端口> "本地/install_houdini_launcher.sh" <用户名>@<服务器IP>:~/
```

示例：

```bash
scp -P 16000 "C:\Users\you\Downloads\install_houdini_launcher.sh" user@30.23.71.74:~/
```

> **注意**：scp 指定端口是**大写 `-P`**（ssh 是小写 `-p`，别搞混）。
> 会提示输入密码，与 ssh 登录同一个密码。

---

## 步骤 2：安装 Launcher（其实只是为了得到命令行工具）

SSH 登录服务器后，在家目录执行：

```bash
cd ~
chmod +x install_houdini_launcher.sh
./install_houdini_launcher.sh
```

- 脚本会提示选择安装目录，直接回车用默认 `/opt/sidefx/launcher` 即可
- 需要 root 权限，脚本会自动用 `sudo` 重跑，输入密码即可

安装完成后，命令行工具位于：

```
/opt/sidefx/launcher/bin/houdini_installer
```

> **为什么不直接运行 launcher？**
> 同目录下还有一个 GUI 程序 `houdini_launcher`，它是图形界面的下载器。
> 在无图形界面的服务器上运行它会报错崩溃（`could not connect to display` / `Qt platform plugin "xcb"`）。
> 我们不用它，改用命令行的 `houdini_installer`。

---

## 步骤 3：创建 settings 文件（存放 SideFX 账号，供免交互下载）

```bash
cat > ~/houdini_settings.ini << 'EOF'
username=你的SideFX账号
password=你的SideFX密码
EOF
```

验证文件已生成：

```bash
cat ~/houdini_settings.ini
```

> ⚠️ 密码以明文存放，**安装完成后务必删除**（见步骤 6）。

---

## 步骤 4：命令行安装 Houdini

```bash
cd /opt/sidefx/launcher/bin/
sudo ./houdini_installer install \
  --product Houdini \
  --version 21.0.729 \
  --settings-file ~/houdini_settings.ini \
  --accept-EULA "SideFX-2021-10-13"
```

### 关于 `--version`
换成你需要的版本号。如果项目组无特殊要求，装最新版即可（版本号从 SideFX 官网获取）。

### 关于 `--accept-EULA`
- 格式为 `SideFX-YYYY-MM-DD`，这是 **EULA 协议的日期**，不是今天的日期。
- 如果日期填错，安装器会**报错并直接告诉你正确的日期**，照着改再重跑即可。例如：
  ```
  Run `houdini_installer eula license.txt` to view the license, then re-run
  the install command and add the arguments --accept-EULA "SideFX-2021-10-13"
  ```
  按提示里的日期填即可。

安装会拉取安装包（数 GB，视网速需要几分钟）。最终看到：

```
Operation finished successfully
```

即安装成功。默认装到 `/opt/hfs21.0.729`，并创建软链接 `/opt/hfs21.0`。

---

## 步骤 5：加载 Houdini 环境并验证

Houdini 需要 source 一个脚本，把 `hython`、`hbatch` 等命令加入 PATH：

```bash
cd /opt/hfs21.0
source houdini_setup
```

看到 `The Houdini 21.0.729 environment has been initialized.` 即成功。

验证命令行工具可用：

```bash
which hython
hython --version
```

> **注意**：每开一个新的 SSH 会话都需要重新 `source houdini_setup`。
> 想省事可以写进 `~/.bashrc`（见步骤 6）。

---

## 步骤 6：配置公司 License 服务器

本公司使用**独立 license 服务器**（不是账号授权）。GUI 上的操作（File → Change License Server → Add Custom Server）在命令行下用 `hserver` 完成。

设置 license 服务器地址：

```bash
hserver -S "http://lightspeed-lic-pcg.woa.com:56000"
hserver -p          # 让 hserver 重新加载配置
```

> 如果 `-p` 未生效，用完整重启：`hserver -q` 退出，再运行 `hserver` 启动。

### 验证 license 配置

查看连接状态（`License Server` 和 `Connected To` 应为公司地址）：

```bash
hserver -l
```

Ping license 服务器（应显示公司地址并 `Successfully pinged`）：

```bash
sesictrl ping
```

**最终验证**——跑一个真正消耗 license 的命令：

```bash
hython -c "import hou; print('License OK:', hou.applicationVersionString())"
```

打印出 `License OK: 21.0.729` 且无报错，即授权彻底通了。

> `sesictrl ping` 成功只代表网络能连到服务器，**不代表有可用 license 席位**；
> 必须靠上面这条 `hython` 命令确认能真正签出 license。
>
> license 服务器设置是**持久化**的，重启后仍指向公司服务器，无需每次重设。

---

## 步骤 7：收尾

删除明文密码文件：

```bash
rm ~/houdini_settings.ini
```

（可选，推荐）让每个新 SSH 会话自动加载 Houdini 环境：

```bash
echo 'source /opt/hfs21.0/houdini_setup' >> ~/.bashrc
```

---

## 常用命令行工具（均无需图形界面）

| 工具 | 用途 |
|---|---|
| `hython` | 带 Houdini 环境的 Python 解释器，跑脚本 |
| `hbatch` | 命令行批处理 `.hip` 文件 |
| `husk`   | 命令行 USD / Solaris 渲染 |
| `mantra` | 命令行渲染 |

---

## 常见问题排查

| 现象 | 原因 / 解决 |
|---|---|
| `could not connect to display` / Qt `xcb` 报错 | 你运行了 GUI 的 `houdini_launcher`。服务器无图形界面，改用命令行 `houdini_installer`。 |
| `settings.ini is not a valid file` | 没创建 settings 文件，见步骤 3。 |
| `You must agree to the SideFX license agreement` | `--accept-EULA` 日期不对，用报错里提示的日期。 |
| `houdini_installer：未找到命令` | 该工具不在 PATH，需用 `./houdini_installer`（前面加 `./`），或进入 `/opt/sidefx/launcher/bin/`。 |
| `sesictrl ping` 指向 `www.sidefx.com` | license 服务器还没改成公司地址，执行步骤 6 的 `hserver -S`。 |
| 新会话里 `hython` 找不到 | 忘了 `source /opt/hfs21.0/houdini_setup`，见步骤 5。 |
