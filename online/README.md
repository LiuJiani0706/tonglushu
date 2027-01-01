# 同路书在线体验版

[打开体验站](https://tonglushu-review-live-lialab-d6gxgtcsud40c9392.webapps.tcloudbase.com/)　[查看本轮核验记录](../docs/online-verification.md)

线上 H5 免注册。浏览器生成随机访客标识，服务端按旅行成员校验访问权限。示例通过标签页切换角色。请只用虚构资料，保护邀请链接。此机制适合公开演示，不适合保存真实票证。

## 构建

使用 Python 3.12 和 Git，在仓库根目录执行以下命令。把示例地址改为自己的 HTTPS 服务地址，末尾保留 /api。

```sh
work=$(mktemp -d)
python3 online/build.py "$work/review" --api https://example.org/api
cd "$work/review"
```

构建脚本依照仓库校验清单复制共享后端和前端，应用 cloud.patch，再加入线上引导页、角色切换和容器配置。它只写入新目录。请仅发布生成的 public 目录。不要直接托管源码目录或上传本地环境文件。

默认构建沿用仓库插画，省略视频折叠栏。若要复原原站的三项静态素材，可在构建前运行以下命令，再给构建命令附加 `--media "$media"`。素材需要原站可用，脚本核验内容摘要。二维码指向比赛体验站，独立部署请替换或移除。

```sh
media=$(mktemp -d)
mkdir "$media/assets"
for f in assets/travelers.jpg demo.mp4 tonglushu.png; do
  curl -fsSL "https://tonglushu-review-live-lialab-d6gxgtcsud40c9392.webapps.tcloudbase.com/$f" -o "$media/$f"
done
```

## 服务端

1. 在独立 CloudBase PostgreSQL 环境中执行一次 schema.sql，启用对应的 Data API。脚本新建专用表和按版本提交的函数。请勿在已建表的环境重复初始化。
2. 以生成的 service 目录作为容器构建上下文，使用其中的 Dockerfile，端口 9000。示例命令为 `docker build -t tonglushu-review ./service`。首次构建需要访问依赖镜像。
3. 在云托管服务端注入下列环境变量，配置成功后发布服务。模型和数据库密钥仅由服务端读取。

| 变量 | 取值 |
|---|---|
| TLS_STORE | cloudbase |
| CLOUDBASE_ENV_ID、CLOUDBASE_APIKEY | 自己的环境编号与服务端 API Key |
| TLS_ALLOWED_ORIGINS | H5 的 HTTPS 来源，不含路径和末尾斜杠，多项用逗号分隔 |
| MODEL_PROVIDER、MODEL_BASE_URL | OpenAI 和硅基流动兼容地址 https://api.siliconflow.cn/v1 |
| MODEL_NAME、MODEL_API_KEY | 账号可用的完整模型 ID 及密钥。演示站使用 DeepSeek-V4-Flash |
| TLS_OCR、TLS_IMAGE_MODEL | model 和对应视觉模型的完整 ID。关闭识图时设 TLS_OCR=off |

容器使用 JiuwenSwarm 与单进程 Uvicorn。云端关闭本机后台提醒和外部地点查询。访问 /api/health 检查配置，再用虚构旅行核实读写和模型调用。公开使用会消耗部署方的资源和模型余额。

## 复测

在生成目录中设置 SITE 为静态站来源，API 为后端地址（含 /api）。Node.js 22 以上运行 `node acceptance.mjs team move`，安装 httpx 的 Python 环境运行 `python3 free.py`。脚本会向指定环境写入虚构行程并调用模型。前者使用模拟页面对象执行真实示例脚本，验证成员权限与两端版本。后者打印北京推荐任务状态和候选地点。它们不覆盖浏览器布局和实体手机。
