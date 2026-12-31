# OperonSI

[English](#operonsi-in-english)

OperonSI 面向生命科学数据分析与科学计算。研究者可以在一张画布上连接算子、替换输入、保存计算图修订，再把一次分析需要的数据、代码和参数封装成计算胶囊。同行拿到胶囊后，可以在具备所需资产的计算根上独立复算，逐步对照原运行记录。

**[平台最新版](https://github.com/lovegavin/OperonSI/releases/latest)**　·　**[累计算子库](https://github.com/lovegavin/OperonSI/releases/tag/operator-libraries)**

[签署协议集](docs/protocol/README.md) 是唯一产品规范，含 11 份协议及索引。源码采用 [Apache-2.0](LICENSE)，另见 [NOTICE](NOTICE) 和[第三方声明](THIRD_PARTY_NOTICES/)。

## 部署 OperonSI 1.1.1

**先确定哪台电脑负责计算。** 如果要把 OperonSI 装到 Linux 服务器，从自己的 Windows 电脑打开网页，就在服务器上执行第 1、2 步，在 Windows 上执行第 3 步。浏览器用户不用安装整套平台。服务器上的一份安装连同它的账户、工作区和计算记录，称为一个“根”。

| 你要做的事 | 从哪里开始 |
| --- | --- |
| 第一次装服务器 | [选包与解压](#install) |
| 服务器已经运行，换一台电脑使用 | [首次连接](#connect) |
| 刚装好，算子列表是空的 | [安装算子和准备资产](#libraries) |
| 已有 1.1.0 预览版 | [更新旧根](#update)，跳过初始化 |
| 网页打不开、证书报警或安装没有生效 | [按现象排查](#troubleshooting) |

<a id="install"></a>
### 1. 选包与解压

按**服务器**的系统选文件。以下教程使用 x86_64（也叫 AMD64）的便携版，内含启动平台用的 Python。下载对应的成品包和校验清单。GitHub 自动生成的 Source code 压缩包是源码，不能用下列命令直接启动。

| 文件 | 用途 |
| --- | --- |
| `operonsi-1.1.1-portable-linux-x86_64.tar.gz` | Linux 服务器全新安装 |
| `operonsi-1.1.1-portable-windows-x86_64.zip` | Windows 服务器全新安装 |
| Windows 安装程序（可选） | Windows 图形化初装。选用安装程序后跳过 ZIP 解压 |
| `OperonSI-Trust.exe` 或带版本号的同名助手 | 给 Windows 用户核对并导入服务器提供的公开证书 |
| 算子库 `.whl`、示例数据 | 服务器启动后按需要单独准备 |

在新建的空目录操作，使用日后负责维护的系统账户。该账户需要能在安装目录内读、写和运行程序。保留足够空间放解压文件、用户数据、计算中间文件、结果和更新包。**不要覆盖已有的 `OperonSI` 目录。** 校验值和可信发布方提供的对应文件 SHA-256 不一致时停止。

#### Linux 服务器

把 Linux 全量包放在服务器维护账户的主目录。若从 Windows 传输，且平时已经能用 `ssh srv` 登录自己的服务器，可以先在 Windows 的下载目录执行下面这条命令。`srv` 要换成自己的服务器别名，或者 `用户名@服务器地址`。

```powershell
scp .\operonsi-1.1.1-portable-linux-x86_64.tar.gz srv:~/
```

登录服务器，在 Linux 终端核对架构和文件。`uname -m` 应当显示 `x86_64`。

```bash
cd "$HOME"
uname -m
sha256sum operonsi-1.1.1-portable-linux-x86_64.tar.gz
```

下面的例子会得到 `~/OperonSI`。如果已有同名路径，命令会停下并打印提示。

```bash
if [ -e "$HOME/OperonSI" ] || [ -L "$HOME/OperonSI" ]; then
  echo "OperonSI already exists"
else
  umask 077
  tar -xzf "$HOME/operonsi-1.1.1-portable-linux-x86_64.tar.gz" -C "$HOME" &&
    cd "$HOME/OperonSI" && ./operonsi --version
fi
```

#### Windows 服务器

将 ZIP 放进当前 Windows 用户的“下载”目录。在 **PowerShell** 中核对文件。如果下载目录另有位置，请修改第一行。

```powershell
$zip = Join-Path $HOME 'Downloads\operonsi-1.1.1-portable-windows-x86_64.zip'
Get-FileHash -LiteralPath $zip -Algorithm SHA256
```

核对无误后解压。这个例子使用当前用户主目录下的 `OperonSI`。

```powershell
$root = Join-Path $HOME 'OperonSI'
if (Test-Path -LiteralPath $root) { throw "OperonSI already exists" }
Expand-Archive -LiteralPath $zip -DestinationPath $HOME
Set-Location -LiteralPath $root
.\operonsi.cmd --version
```

两种便携包都应看到 **1.1.1**。如果显示目录已存在或解压失败，请先处理错误，勿继续初始化。

#### Windows 图形安装程序

也可运行 `operonsi-1.1.1-setup-windows-x86_64.exe`，选择本机空目录。默认在 `$env:LOCALAPPDATA\Programs\OperonSI Studio`。完成安装后打开「OperonSI Studio」快捷方式。首次启动时确认创建 `owner`，妥善保存初始密码和恢复密钥。按提示输入管理员账户和密码，保留前台服务窗口。

另开 PowerShell，在**实际安装目录**查询地址和证书。以下命令适用于默认位置。

```powershell
Set-Location -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\OperonSI Studio')
.\service.cmd status
```

如果已经显示 `running`，跳过第 2 步的初始化和启动操作。从输出中读取地址，按第 3 步连接。后续操作使用 `owner` 替换示例中的 `admin`。

### 2. 创建第一个管理员并启动服务

以下命令只在**全新安装**中执行一次。先在服务器的安装目录生成一次性授权，再建立名为 `admin` 的首位管理员，并赋予唯一的所有者权限。`admin` 是示例用户名。

**Linux**

```bash
cd "$HOME/OperonSI" &&
  ./operonsi account bootstrap-token &&
  ./operonsi account bootstrap --user admin
```

**Windows PowerShell**

```powershell
Set-Location -LiteralPath (Join-Path $HOME 'OperonSI')
.\operonsi.cmd account bootstrap-token
.\operonsi.cmd account bootstrap --user admin
```

第一条命令写入本机授权文件并提示有效期。第二条命令会显示两项只显示一次的信息。将 `One-time password` 存进密码管理器，第一次启动和登录时用它。将 `Recovery secret` 另行安全保存，用于账户恢复。不要把两项内容放进公开截图、聊天、脚本或项目目录。

**在同一安装目录启动服务。** 示例统一用 `18765`，省略 `--port` 时通常为 `8765`。输入密码时屏幕上没有字符是正常的，输入完按回车。

```bash
./service.sh start --user admin --port 18765
./service.sh status
```

```powershell
.\service.cmd start --user admin --port 18765
.\service.cmd status
```

看输出中的四项信息。

| 看到什么 | 下一步怎么做 |
| --- | --- |
| `OperonSI running` 和进程号 | 服务已经在后台运行，可以关闭网页。系统重启后要重新启动服务 |
| `Studio` | 复制这一行的完整 `https://` 地址给用户，保留端口号 |
| `Local HTTPS trust certificate` | 找到这里列出的 `workspace/data/OperonSI-Trust.cer`，只把这个公开文件发给用户 |
| `SHA-256` | 这是证书的指纹。通过电话、当面或另一个可信渠道提供给用户核对 |

正常启动会选取服务器当前可用的内网地址。如果只显示 `Local access only`，本机能打开，其他电脑还连不上。请检查服务器网络，再按第 7 步正常停止并重新启动。给同事的地址不能写 `localhost` 或 `127.0.0.1`，它们永远指向正在使用浏览器的那台电脑。

<a id="connect"></a>
### 3. 在另一台电脑首次连接

例如服务器报告 `https://192.168.1.20:18765/`，请用管理员实际发给你的地址。**只支持 HTTPS。** 第一次需要核实收到的证书确实属于这台服务器。信任证书后仍需用自己的 OperonSI 账户登录。

1. 管理员从服务器复制上一步指定的 `OperonSI-Trust.cer`。如果已配置 `srv` 这个 SSH 别名、按上述位置安装，Windows 用户可在空文件夹运行 `scp srv:~/OperonSI/workspace/data/OperonSI-Trust.cer .`。也可以让管理员直接交付文件。任何人都不需要服务器的私钥、`secrets` 目录或整个工作区。
2. 在 Windows 上，将这个 `.cer` 与可信来源的信任助手放在同一文件夹。保留证书原文件名，双击助手，粘贴管理员另外提供的完整 64 位指纹。助手比较的是证书本身的 SHA-256，直接计算文本文件的散列会得到另一个值。
3. 只有指纹匹配且你信任管理员时才点「仅为当前用户导入」，确认系统提示。这会让当前 Windows 用户信任该根签发的证书，也可能影响其他内网站点。指纹不符就取消。关闭并重新打开浏览器，再输入完整地址。
4. 显示 OperonSI 登录页且浏览器没有证书警告后，输入个人账户密码。首次登录后在「右上角账户菜单 → 我的 → 修改密码」中输入当前密码和两遍新密码。重新登录。以后启动或停止这个根也用改后的管理员密码。

同一根正常重启、更新或更换内网 IP 后会沿用原来的签发证书。服务器换 IP 时先重启服务，再重新分发新地址。换电脑、换系统用户或连接另一个根时，要单独确认信任。独立管理证书的浏览器、程序或智能体也需要在各自的设置中配置这份公开证书。临时跳过浏览器警告无法替其他程序建立信任。

如果单位已提供与访问地址匹配的 HTTPS 证书，可在 `start` 命令中同时加 `--tls-cert` 和 `--tls-key`，分别给出服务器上的 PEM 证书链和私钥文件路径。客户端按单位的方式验证证书。仅指定这两个参数的路径，切勿把私钥内容写进命令行。

### 4. 分配账户和接入工具

首位管理员在「我的 → 管理账户」创建普通用户，逐人交付初始密码。只有持所有者权限的管理员能升降管理员权限或转交所有权。每个人都有私有工作区。管理员可以设置存储空间、上传速度、下载速度、月上传量、月下载量。以使用者为准，从电脑发到服务器算上传，反向算下载，本机连接也计量。`0` 表示不限，月度按根时区结算，默认 UTC。根工作区的传输记在根上，另记操作人。

- **浏览器**直接打开服务地址。使用「我的 → 工作区」上传和下载，只有这时才选择电脑上的文件或保存位置。
- **命令行**可以在客户端解压与客户端系统匹配的便携包，只用其中的 `operonsi` 或 `operonsi.cmd`。无需在客户端初始化或启动另一个根。以下命令在客户端程序目录运行，假定已核实的公开证书放在当前目录。`--ca-file` 只为本次连接指定证书，不改系统信任。

```bash
./operonsi --url https://192.168.1.20:18765 --ca-file ./OperonSI-Trust.cer --user alice status
```

```powershell
.\operonsi.cmd --url https://192.168.1.20:18765 --ca-file .\OperonSI-Trust.cer --user alice status
```

把示例地址和 `alice` 换成自己的。按提示输入密码，成功后会返回 JSON。将末尾的 `status` 改成 `catalog` 可查看当前账户可用命令。上传和下载可分别替换为 `upload --from ./trees.csv --to '~/data/'` 和 `download --from '~/data/trees.csv' --to ./trees-copy.csv`，下载目标用尚未占用的文件名。

- **智能体与程序**在「右上角账户菜单 → 我的 → 个人密钥」分别选择 MCP 或 API，填写容易辨识的名称，按需选择权限和有效期。签发后立即安全保存仅显示一次的配置。智能体使用配置中的 `/mcp`，程序使用 `/api/execute`。两者与 Studio 共用同一服务、账户和画布，各自用自己的密钥。不再使用时单独撤销。

#### 可选的站外邮箱提醒

**站内邮件开箱即用。** 如果还要给用户的外部邮箱发送来信提醒，在服务器上为启动 OperonSI 的进程设置下表中的环境变量。请用发信服务提供的实际参数。只需配置一次并重新启动，此后使用同一套启动环境。

| 变量 | 填写内容 |
| --- | --- |
| `OPERONSI_SMTP_HOST` | 发信服务器名称 |
| `OPERONSI_SMTP_MODE`、`OPERONSI_SMTP_PORT` | 根据服务商要求选择 `starttls` 和 `587`，或 `tls` 和 `465` |
| `OPERONSI_SMTP_FROM` | 服务商允许使用的发件地址 |
| `OPERONSI_SMTP_USER`、`OPERONSI_SMTP_PASSWORD` | 如需认证，通过服务器的保密配置提供账号和发信授权码。不要将授权码写进共享区、命令历史或分发包 |
| `OPERONSI_MAIL_PROBES` | 可留空。需要检查特定域名时，填写有权测试的收件地址，多个地址用英文逗号隔开。只检查发信服务是否接受收件地址，不发送测试邮件 |

用户在「工作区 → 站内邮件 → 提醒设置」展开内置名单。收件地址中 `@` 后的完整域名必须在名单内，服务器无需也不能另设名单。填写本人邮箱，点「发送验证码」，在 10 分钟内完成绑定。站外提醒只说明收到了谁的来信，正文、标题、链接和附件留在站内。旧版绑定的域名如果不在名单中，请更换邮箱或取消绑定。

根约每分钟检查发信服务一次。重新打开「提醒设置」可见最近一次检查结果和响应时间。未设置测试地址的域名显示「未验证」，仍可申请验证码。响应时间只计根与发信服务之间的一次往返。服务接受请求后仍可能退信，不能据此判断用户已经收到或阅读。

<a id="libraries"></a>
### 5. 安装算子和准备资产

新根的算子库和资产计划可以都是空的。平台自带的是启动程序所需环境。**Seed 要单独安装**，也可以仅从已经审查过的胶囊中提取所需算子。算子会执行代码，目前还没有内置文件防火墙和完整的胶囊运行沙箱。只在受控环境中使用已审查的材料。校验文件是否完好不能代替对代码来源的判断。

管理员在「我的 → 工作区 → 根工作区」进入相应目录，点「上传文件」并等到完成。路径中的 `@root/` 表示本根的共享备料区，不能从个人目录直接安装。

| 共享目录 | 放什么 | 接下来在哪里操作 |
| --- | --- | --- |
| `@root/operator-packages/` | 保留原文件名的算子库 `.whl`。如果拿到合集 ZIP，先在自己的电脑解压出单个包 | 资源与管理 → 算子库 |
| `@root/capsules/` | 管理员已审核、准备用来提取算子的 `.opcapsule` | 资源与管理 → 算子库 |
| `@root/root-packages/` | 与服务器平台匹配、仍处于压缩状态的更新包 | 我的 → 更新 |
| `@root/asset-plans/` | 根根据已安装的算子生成的计划 | 资源与管理 → 资产库 |

这些目录由系统维护。共享区不能新建文件或文件夹，也不能复制、剪切和粘贴。普通用户可以在「工作区 → 站内邮件」附上个人工作区的算子库包或胶囊，请管理员审核。发送前检查是否包含不宜分享的原始数据或源代码。收信、审核入库和安装是三个独立步骤。

**选择一种安装方式。**

- **已有算子库包**。在「算子库」点「选择共享算子库包」，选中 `.whl`，核对包名、版本、摘要和算子列表，点「确认安装」。在下方已安装列表中确认名称和版本。
- **只有胶囊**。在「算子库」点「选择共享胶囊」，选中已审核的胶囊。保留默认胶囊号，或改名为 `trees-demo` 之类的名称。自定义名用小写字母开头，限小写字母、数字和连字符，最长 64 个字符。点「确认提取」。新生成的 `.whl` 会自动选中并重新核验。**还要点「确认安装」**。如果中途离开，可返回「选择共享算子库包」重新选中生成的文件，无需再提取一次。

**再部署资产。** 安装成功后进入「资源与管理 → 资产库」，刷新，选择「原始算子库与版本」。勾选需要的算子，点「生成资产计划」。在「共享资产计划」找到对应条目，点「核对部署」，核对文件、体积、下载数量和摘要后点「确认部署」。等到显示「部署完成」。已具备的文件会被复用。涉及多个原始库时，请逐个库完成。

以 `trees_31.opcapsule` 为例，若将提取的集合命名为 `trees-demo`，安装列表显示 `trees-demo@1.0.0`。资产库仍按 `operonsi-seed@2.7.1` 归类，可以按集合名筛选。展开「安装集合」可见它只提供 `read_table`、`zscore`、`to_csv` 三个算子。这个示例只需要一份共同的运行时资产，约 37.8 MiB。

首次部署缺失资产需要**服务器**能够访问已核准的下载来源。计划只能由管理员从本根已安装算子生成，不能导入、编辑、链接、导出或直接从胶囊生成。把运行时 ZIP 当作算子包上传不会完成部署。

### 6. 跑一次计算并取回结果

个人工作区中的 `~/` 表示登录账户自己的空间。系统创建的几个目录不能删除或改名。个人区可新建文件和文件夹，复制、剪切、粘贴和重命名普通文件。点击「修改时间」可在最新和最早优先之间切换。

| 目录 | 适合放什么 |
| --- | --- |
| `~/graphs/` | `.opgraph` 计算图文件 |
| `~/capsules/` | 用于自己核验和运行的 `.opcapsule` |
| `~/data/` | 读取器的输入文件和提取出来的结果 |
| `~/receipts/` | 系统记录的运行回执 |
| `~/mailbox/` | 收件、已发送、草稿、通知和回收站 |

若有随试用资料提供的树木测量示例，先按第 5 步准备三个算子及资产，然后按以下任一方式验证。

1. **从图开始**。在「我的 → 工作区 → 我的工作区」分别上传 `trees.csv` 到 `~/data/`、`trees_31.opgraph` 到 `~/graphs/`。在「计算图」打开图文件，或到「计算胶囊 → 我的图文件」点开。交换图不含原数据路径，需要为输入 `trees` 重新选择 `~/data/trees.csv`。检查图、保存修订、打包胶囊，然后核对并提交运行。缺少算子时，先补齐提示中列出的库、版本和算子，再打开图。
2. **从胶囊开始**。上传 `trees_31.opcapsule` 到 `~/capsules/`，从「计算胶囊 → 我的胶囊文件」打开，核验内容并确认导入，再在画布核对后提交运行。刚上传的文件和已导入的运行记录分开显示。打开文件、导入和提交运行各有一步。
3. **核对结果**。在「资源与管理 → 运行回执」打开本次运行。成功后点「提取结果」，选择 `standardized`，保存到个人目录，再从工作区下载。与 `expected.csv` 对照，应有 31 行数据，包含 `Girth`、`Height`、`Volume` 和 `rownames` 四列。第一行的前三个数约为 `-1.576854`、`-0.941647`、`-1.208855`。

新建画布时，系统自动生成**图标识**。在**图名称**里填写标题，例如“31 棵树的标准化分析”。名称可重复，也可以留空，空白标签会显示“未命名图”和编号。改名后再保存，会在同一标识下生成新修订。点「图详情」可查看标识。要保留原图并独立修改，点「复制为新图」，在新标签里修改后保存。导入的图沿用文件中的标识。

**通过站内邮件交给同事复算**时，保留默认的原始数据，先把胶囊保存到个人工作区。在「工作区 → 站内邮件 → 写信」选择同一根的收件人，添加胶囊，确认数据和算子源码可以分享后再发送。收件人打开邮件，点「存入个人工作区」，再按上面的胶囊步骤核验、导入并运行。胶囊不携带运行时资产和运行产生的结果。

勾选「不打包原始数据」后，只有原根的原账户保留原图修订、绑定和未变化的文件时才能运行。收件人即使有同名且内容相同的文件，也只能查看这份胶囊。要改用自己的数据，请让对方另发图文件，打开图、重新选择个人文件、保存并打包新的胶囊。

关闭浏览器会中断正在传输的文件。重新登录后检查传输状态，按提示继续。已被服务器接受的运行可以在断开连接后继续。重新连接先查看回执，避免重复提交。两台服务器之间交换文件时，先下载到本机，再登录另一个根上传。

<a id="update"></a>
### 7. 日常启停与更新旧根

仍从原来的安装目录运行。每次启动和停止都需要输入有效管理员当前的密码。`status` 只看状态。要换端口，先正常停止并等到 `OperonSI stopped`，再用新的端口启动。正在处理任务时停止可能需要等待，检查状态后再操作。不要在服务还运行时删除目录。

| 操作 | Linux | Windows PowerShell |
| --- | --- | --- |
| 查看状态 | `./service.sh status` | `.\service.cmd status` |
| 请求停止 | `./service.sh stop --user admin` | `.\service.cmd stop --user admin` |
| 再次启动 | `./service.sh start --user admin --port 18765` | `.\service.cmd start --user admin --port 18765` |

#### 7.1 Linux 便携版从 1.1.0 更新

**先看旧安装包的 SHA-256。** 在旧包所在目录执行 `sha256sum operonsi-1.1.0-portable-linux-x86_64.tar.gz`。不同批次的预览包都显示 1.1.0，接受的更新包有区别。

| 现用的 Linux 预览包 | 选哪个文件 |
| --- | --- |
| Trial-15，原包摘要 `f0684b852eeb08d3dd6bb496db319e6a65913b670e73971151551dca5dddb70c` | 可以直接用第 1 步的 Linux 全量包。下面的兼容包也已实测通过 |
| 更早的预览版，或者找不到原包 | 先选兼容包。新版全量包新增的卸载工具可能被旧版校验器拒绝。遇到拒绝就保留原根，切勿跳过校验 |

下载 `operonsi-1.1.1-update-from-1.1.0-linux-x86_64.zip` 时，先核对外层 ZIP 的摘要，然后**只解开 ZIP 这一层**。取出 `update-from-1.1.0/operonsi-1.1.1-portable-linux-x86_64.tar.gz`，保留原名和压缩状态。这个文件与全量包同名，分开放置。上传时用内层文件的摘要。

在发布页下载 `SHA256SUMS.txt`。全量包对照清单中的同名条目，兼容包的内层文件对照带 `update-from-1.1.0/` 前缀的条目。即使两个文件同名，也要分别核对。

1. 先核对服务地址、原版本和当前账户，安排好备份。需要做文件级备份时，先停止服务，确认已停，完整保存安装目录及 `workspace`，在受保护的位置保管，随后从原目录重新启动。备份含密钥和私人数据，不能作为分发包。
2. 在管理员「我的 → 工作区 → 根工作区 → root-packages」上传选定的 **.tar.gz** 文件。使用同一账户进入「我的 → 更新」。如有校验清单，先填对应文件的 64 位 SHA-256，再点「选择共享便携包」。
3. 等待校验完成，核对来源、摘要和目标版本 `studio-v1.1.1`，点「确认热更新」并确认提示。显示「已热更新至 1.1.1」后刷新浏览器。再核对账户、原有图、已安装库和回执。
4. 更新必须是同平台、更高版本的便携包。不要传 Windows 安装程序、源码 ZIP 或算子库合集。遇到中断先点「刷新状态」，避免重复安装。热更新切换应用，原有外层服务程序要到下一次正常重启才会重新加载。兼容包不补装旧安装目录中缺少的本机卸载脚本。

#### 7.2 Windows 便携版从 1.1.0 更新或迁移

用 `Get-FileHash -Algorithm SHA256` 核对原安装 ZIP。**仅 Trial-14**（原包摘要 `261c40f4bebd7b2d756ff7baa129f7369db50d85309560fd6ef1d98088380948`）已验证支持通过共享区更新。先备份整个根。下载 `operonsi-1.1.1-update-from-1.1.0-windows-x86_64.zip`，核对摘要，只解压外层。在 `update-from-1.1.0/` 取出 `operonsi-1.1.1-portable-windows-x86_64.zip`，核对清单中带目录前缀的摘要。按 7.1 的步骤 2 和 3 上传这个**内层 ZIP** 并确认更新。继续使用原有证书、私钥路径和启动选项。兼容更新不补装缺少的卸载脚本。成功后跳过以下迁移步骤。

**旧版或无法核对版本时，安排停机迁移。** 如果原目录没有 `service.cmd`，先按原版方式正常停止服务，确认进程已退出，再从第 2 步开始。

原 ZIP 摘要为 `d8041ded3846dde05a104cdfb650f339295b8fcdb8fa55b7656d0543e8a1a969` 的 Windows 预览版会拒绝 1.1.1 热更新。**只在 Windows 上运行服务器时才需要这段操作。** Windows 浏览器连接 Linux 服务器的用户按 7.1 操作即可。

1. 在维护时段开始前通知用户停止写入。确认没有运行中的任务、传输、更新或待执行的卸载。记下旧安装目录、端口、启动选项和原证书指纹。下面假设目录为 `$HOME\OperonSI`、管理员为 `admin`、端口为 `18765`。按实际情况替换。在旧根中停止服务，等到明确显示 `OperonSI stopped`。

```powershell
Set-Location -LiteralPath "$HOME\OperonSI"
.\service.cmd stop --user admin
.\service.cmd status
```

2. 关闭使用旧目录的程序。做好完整离线备份，限制只有原维护账户可访问。打开 PowerShell，以下命令会在**同一磁盘**解压全新程序并复制旧工作区，原目录保持原样。确认 ZIP 路径正确，两个临时目录名都未使用。不要在新目录初始化账号或启动服务。

```powershell
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $HOME
$zip = "$HOME\Downloads\operonsi-1.1.1-portable-windows-x86_64.zip"
$expected = Read-Host '粘贴发布页 SHA256SUMS.txt 中该 Windows ZIP 对应的 64 位 SHA-256'
if ($expected -notmatch '^[0-9a-fA-F]{64}$' -or (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) { throw 'ZIP 校验失败' }
if ((Test-Path -LiteralPath .\OperonSI-next) -or (Test-Path -LiteralPath .\OperonSI-old)) { throw '暂存或备份目录已存在' }
if (-not (Test-Path -LiteralPath .\OperonSI\workspace -PathType Container)) { throw '未找到原工作区' }
Expand-Archive -LiteralPath $zip -DestinationPath .\OperonSI-next
if (Test-Path -LiteralPath .\OperonSI-next\OperonSI\workspace) { throw '目标工作区已存在，禁止合并' }
robocopy .\OperonSI\workspace .\OperonSI-next\OperonSI\workspace /E /COPY:DAT /DCOPY:DAT /XJ /R:1 /W:1
if ($LASTEXITCODE -ge 8) { throw '工作区复制失败，勿继续' }
```

3. 核对工作区里的相对路径、空目录、文件内容和隐藏文件。下面这段校验遇到目录联接或符号链接会停止，请单独核查。新目录应使用受保护的访问权限，工作区包含账号、私钥和用户数据。保留新版程序和脚本，勿混入旧版 `python` 目录。

```powershell
function Get-OperonWorkspaceInventory([string]$Directory) {
    $base = (Resolve-Path -LiteralPath $Directory).Path
    foreach ($item in Get-ChildItem -LiteralPath $base -Recurse -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '发现链接，请单独核查' }
        $relative = $item.FullName.Substring($base.Length)
        if ($item.PSIsContainer) { "D $relative" }
        else { "F $relative $((Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash)" }
    }
}
$oldFiles = @(Get-OperonWorkspaceInventory .\OperonSI\workspace)
$newFiles = @(Get-OperonWorkspaceInventory .\OperonSI-next\OperonSI\workspace)
if (-not $oldFiles.Count -or (Compare-Object $oldFiles $newFiles -CaseSensitive)) { throw '工作区比对失败，勿切换' }
```

4. 仅在以上命令全部成功且服务仍停止时，将旧目录改名保存，新目录放回原来的绝对路径。查看版本，确认显示 `1.1.1` 后，用原管理员账号和密码启动，沿用原端口及必要的启动选项。

```powershell
Rename-Item -LiteralPath .\OperonSI -NewName OperonSI-old
Move-Item -LiteralPath .\OperonSI-next\OperonSI -Destination .\OperonSI
Set-Location -LiteralPath .\OperonSI
.\operonsi.cmd --version
```

```powershell
.\service.cmd start --user admin --port 18765
.\service.cmd status
```

5. 先核对证书指纹和原账号，打开旧图、工作区数据、算子库、资产和回执，重启后再检查一次，确认无误后恢复使用。不要同时启动两份根。

**回退**需要先停下新版并确认已停止，再将新版整个目录另行保存。把未改动的 `OperonSI-old` 改回 `OperonSI`，使用旧版启动参数恢复。若新版已经接收了新数据，先保全这份数据并核对差异。旧备份只含迁移前的数据，不能让旧程序直接打开迁移后的工作区。

### 8. 预约或取消整根卸载

**这会在 60 天通知期结束后永久删除整套安装、全部账户、个人工作区、邮件、算子库、资产和运行结果。** 只想关机、换端口或暂时停用时，用第 7 步的 `stop` 即可。

由负责安装的系统用户在带卸载工具的安装目录操作。Linux 需要该用户能使用 `/usr/bin/crontab` 且定时服务正常，Windows 需要任务计划程序。只选下表中需要的一项，先查状态。

| 操作 | Linux | Windows PowerShell |
| --- | --- | --- |
| 查看，安全且不会预约 | `./uninstall.sh status` | `.\uninstall.cmd status` |
| 确定要删除整个根时才预约 | `./uninstall.sh schedule` | `.\uninstall.cmd schedule` |
| 删除开始前取消 | `./uninstall.sh cancel` | `.\uninstall.cmd cancel` |

预约时再次核对路径、根标识和日期，按提示输入当次确认短语。使用 `status` 确认待执行状态和截止时间。用户会收到站内通知，通知期内仍可使用服务。重复预约不会重置期限。取消后再次查看状态，确认没有待执行的卸载计划。浏览器、API、MCP 和远程命令不能卸载根。卸载不会替客户端移除已建立的信任。

<a id="troubleshooting"></a>
### 9. 按现象排查

| 现象 | 检查方法 |
| --- | --- |
| 启动失败或端口被占用 | 在原安装目录执行 `./service.sh status` 或 `.\service.cmd status`，查看 `workspace/data/service.log` 末尾。已有实例在运行就用它报告的地址。若端口由其他服务占用，选择空闲端口并通知用户新地址。不要按端口号强行结束进程 |
| 服务器自己能打开，另一台电脑超时 | 核对 `status` 报告的内网地址和端口。确认两台电脑所在网络允许互访，服务器和网络管理规则允许这台客户端访问选定端口。只绑定 `--host 127.0.0.1` 时仅本机可用 |
| 能连接但提示证书错误 | 检查 `https://`、IP、系统时间和当前根的指纹。换过服务器地址就重启服务并使用新地址。证书资料损坏时保留原件，检查完整备份，避免自行删掉密钥重建 |
| 浏览器正常，CLI 或 MCP 报证书错误 | 确认该程序使用的地址及证书。CLI 用 `--ca-file` 指定已核对的公开证书，智能体检查自己的证书设置和 `/mcp` 地址 |
| 看不到安装文件或图文件 | 先确认账户、所在目录、文件扩展名和格式。安装只列对应共享区，图和运行用胶囊只列个人区。文件选择器会过滤不匹配的后缀 |
| 提取成功但没有新算子 | 在算子库确认是否已点「确认安装」。若提示同名包，选择已有包重新复核。内容不同的同标识算子不能靠改集合名解决 |
| 计划能生成却部署失败 | 看服务器能否从核准来源下载，检查空间、时间和证书。若系统提示缺少经审核的来源，联系维护者核对算子声明，不能在计划里手填网址 |
| 更新没出现确认按钮 | 检查管理员权限、是否由便携版启动、包的平台和版本、共享目录及校验值。1.1.0 预览版请对照第 7 步按服务器系统选择升级方式 |

向维护人员求助时，可提供系统类型、平台版本、出现问题的步骤和脱敏后的错误提示。不要发送密码、恢复密钥、访问密钥、私钥、完整工作区或原始数据。

---

# OperonSI in English

[中文](#operonsi)

OperonSI is a workspace for life science data analysis and scientific computing. Researchers connect operators on one canvas, replace inputs, save graph revisions, and package the data, code and parameters for an analysis into a computation capsule. A colleague can rerun that capsule independently on a root with the required assets and compare each step with the original run record.

**[Latest Studio release](https://github.com/lovegavin/OperonSI/releases/latest)** · **[Cumulative operator libraries](https://github.com/lovegavin/OperonSI/releases/tag/operator-libraries)**

The [signed protocols](docs/protocol/README.md) are the sole product specification. The source is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES/).

## Deploying OperonSI 1.1.1

Run the server steps on the machine that will store data and run computations. Browser users only need its HTTPS address, verified trust certificate and an account. One installation and its workspaces form a root. For an existing 1.1.0 root, skip initialization and follow the update instructions below.

### Install and start a new root

Choose the portable archive for the **server**. Check the archive SHA-256 against a trusted distribution manifest before unpacking. Use an account with permission to create and run programs in the destination. Use a new local directory and keep it separate from any previous installation. The portable release includes Python for the service. Operator wheels and their runtime assets are separate.

**Linux x86_64**. Copy the full archive to the server account’s home directory. Run `uname -m` and `sha256sum ~/operonsi-1.1.1-portable-linux-x86_64.tar.gz`. After verification, run these commands only if `~/OperonSI` does not exist.

```bash
if [ -e "$HOME/OperonSI" ] || [ -L "$HOME/OperonSI" ]; then
  echo "OperonSI already exists"
else
  umask 077
  tar -xzf "$HOME/operonsi-1.1.1-portable-linux-x86_64.tar.gz" -C "$HOME" &&
    cd "$HOME/OperonSI" && ./operonsi --version &&
    ./operonsi account bootstrap-token &&
    ./operonsi account bootstrap --user admin
fi
```

**Windows x86_64**. Save the full ZIP in Downloads. In PowerShell, run `Get-FileHash -Algorithm SHA256 "$HOME\Downloads\operonsi-1.1.1-portable-windows-x86_64.zip"`. After verification, use the commands below. The graphical installer defaults to `$env:LOCALAPPDATA\Programs\OperonSI Studio`. If you used the shortcut to create `owner`, leave its foreground service window open, skip the ZIP steps and check status in the actual installation folder using a separate terminal. Use `owner` in place of `admin`.

```powershell
$root = Join-Path $HOME 'OperonSI'
if (Test-Path -LiteralPath $root) { throw "OperonSI already exists" }
Expand-Archive -LiteralPath "$HOME\Downloads\operonsi-1.1.1-portable-windows-x86_64.zip" -DestinationPath $HOME
Set-Location -LiteralPath $root
.\operonsi.cmd --version
.\operonsi.cmd account bootstrap-token
.\operonsi.cmd account bootstrap --user admin
```

Save the one-time password and recovery secret securely and separately. They appear once. The bootstrap commands are only for first use. The first administrator has the ownership grant. Use the initial password when prompted to start the service. Password input is hidden.

| Action | Linux | Windows PowerShell |
| --- | --- | --- |
| Start | `./service.sh start --user admin --port 18765` | `.\service.cmd start --user admin --port 18765` |
| Check | `./service.sh status` | `.\service.cmd status` |
| Stop | `./service.sh stop --user admin` | `.\service.cmd stop --user admin` |

Wait for `OperonSI running` and copy the exact Studio URL. Startup selects private LAN addresses and loopback. The default port is 8765 unless configured otherwise. A background service does not automatically restart after a reboot. To change ports, stop it, wait for `OperonSI stopped`, and start again. Allow running work to drain.

### Connect and verify

1. Share only the public `workspace/data/OperonSI-Trust.cer` and the Studio URL. Send the SHA-256 fingerprint from `status` over an independent trusted channel. Keep private keys on the server.
2. On Windows put the public certificate alongside the trust helper. Run the helper, paste the independently verified fingerprint and approve import for the current user only if you trust the administrator. This can affect other intranet sites. The fingerprint covers the decoded certificate. A hash of the PEM file will differ. Reopen the browser. When using an organization-issued certificate, supply both `--tls-cert` and `--tls-key` at startup and use the organization’s trust configuration.
3. Open the reported HTTPS URL, sign in and change the initial password under **Profile → Change password**. Sign in again and use the new password for service control. Create separate ordinary accounts under **Manage accounts**. Only the administrator holding ownership can promote another administrator.
4. For a CLI check, substitute your URL and username in `./operonsi --url https://192.168.1.20:18765 --ca-file ./OperonSI-Trust.cer --user alice status`. On Windows use `.\operonsi.cmd`. This requires a verified local copy of the public certificate and leaves system trust unchanged. Issue separate scoped credentials under **Profile → Personal credentials** for each API client (`/api/execute`) and agent (`/mcp`). Each client must trust the server independently.

If only the host connects, check that the URL contains a reachable server address. `localhost` always refers to the machine running the client. Check the port, network policy and host firewall. If the address changed, restart the service, check the new URL and compare the certificate fingerprint. A certificate warning requires verification before login. For startup failures, inspect `workspace/data/service.log` without sharing secrets.

### Optional external mail notifications

Internal mail works without a mail server. To enable external notifications, supply the start process with the SMTP host, sender, transport, port and protected credentials listed in section 4, then restart. No site-specific domain list is required or accepted. Optional relay probes use only authorized test addresses on built-in domains and send no message. In **Workspace → Mail → Notifications settings**, expand the supported domains, enter your own address and verify it within ten minutes. Only the sender and fact of receipt leave the root. The displayed response time measures the relay round trip. Acceptance does not confirm receipt or reading.

### Install operators and run an example

1. An administrator uploads an approved `.whl` to `@root/operator-packages/` through **Profile → Workspace → Root workspace**. In **Libraries**, choose the shared wheel, review its origin, digest and operator identities, then confirm installation. A clean root has no preinstalled Seed library. Review code before trusting it. Full execution sandboxing and an integrated file firewall are future work.
2. Alternatively, stage a reviewed `.opcapsule` in `@root/capsules/`. Choose the shared capsule in **Libraries**. Keep its ID or supply a name such as `trees-demo`. Confirm extraction, inspect the newly selected wheel and click **Confirm installation** separately. Extracting creates a package only. Review an existing wheel instead of extracting the same name twice.
3. Under **Assets**, choose the original library and version, select operators, generate a plan, review its files and digest, then confirm deployment. A collection may have a different name. The trees example uses three operators from `operonsi-seed@2.7.1`. The server needs access to approved sources for missing assets. Only the root generates plans in `@root/asset-plans/`.
4. For the optional trees sample, upload `trees.csv` to `~/data/` and `trees_31.opgraph` to `~/graphs/` in your personal workspace. Open the graph, bind `trees` to the uploaded CSV, check and save a revision, build a capsule and confirm the run. Alternatively upload `trees_31.opcapsule` to `~/capsules/`, verify, import, review and submit. A capsule omitting raw inputs can run only under its original account on the original root with unchanged bindings.
5. Open the run receipt, extract `standardized` into a personal directory and download it. Compare the 31 data rows with `expected.csv`. Closing the client interrupts transfers. Accepted jobs remain on the server. Check receipts before resubmitting.

New canvases generate a unique graph ID automatically. Edit the name in the toolbar. Names are optional and can repeat. Under **Graph details**, choose **Duplicate as a new graph** to save a separate copy. Imported graphs retain their IDs.

To share a reproducible run, keep the data in the capsule, save it to your workspace, then use **Workspace → Mail → Compose**. Verify that you can share the inputs and source. The recipient saves the attachment, inspects it, confirms import and submits a run. Local references remain read-only for other accounts even with identical files. To use different inputs, exchange the graph, bind personal files and build a new capsule.

### Updates and scheduled removal

**Linux 1.1.0 portable preview.** Securely back up the complete stopped root, then restart it. The Trial-15 archive with SHA-256 `f0684b852eeb08d3dd6bb496db319e6a65913b670e73971151551dca5dddb70c` accepts both Linux packages in section 7.1. For older previews, use `operonsi-1.1.1-update-from-1.1.0-linux-x86_64.zip`. Verify the outer ZIP, extract it once and find the still-compressed `.tar.gz` under `update-from-1.1.0/`. Compare the inner archive with the compatibility checksum in 7.1. Keep it separate from the full archive with the same filename. The compatibility package does not add missing local uninstall scripts.

Upload the selected Linux `.tar.gz` to **Profile → Workspace → Root workspace → root-packages**. Under **Profile → Updates**, enter that file’s SHA-256, select the shared package, verify `studio-v1.1.1` and confirm. Refresh and check your account, existing libraries, plans, data and receipts. If interrupted, refresh the update status before trying again.

**Windows 1.1.0 portable preview.** For the Trial-14 digest in section 7.2, back up the root, verify the Windows compatibility ZIP, unpack only its outer layer and upload the verified inner ZIP to the shared root packages folder. Confirm the update in Studio and retain the existing certificate and startup flags. This update does not add missing uninstall scripts. Other Windows previews should use the stopped migration below. If Windows is only the client, update the Linux server as above. On a Windows server, use the PowerShell blocks in section 7.2 with the actual account, paths and port.

1. Pause writes, finish jobs and transfers, check pending maintenance and record the certificate fingerprint. Stop the service, verify `OperonSI stopped` and make a private offline backup of the entire installation.
2. Verify the new ZIP. Extract it on the same volume into a fresh directory. Leave the new program files intact. Do not initialize or start it. Copy the entire old `workspace`, including hidden files and secrets, into the new root only if no target workspace exists. Compare paths, directories and SHA-256 digests. Stop on any difference or link that needs review.
3. Rename the original installation for rollback. Place the new installation at the original absolute path, check `1.1.1` and start with the existing account and service settings. Check trust, logins, files, libraries, assets and receipts before and after a restart. Resume writes only after verification.
4. If rollback is necessary, stop the new service and set its entire directory aside. Restore the untouched old folder to its original path and use its previous startup options. Preserve any new writes separately. Never open the migrated workspace with the old program or run both copies together.

Only the local installation owner can schedule removal. Check `./uninstall.sh status` or `.\uninstall.cmd status`. Use `schedule` only if you intend to permanently delete all accounts, workspaces, mail, assets and results after 60 days. Review the path, deadline and confirmation phrase. Use `cancel` before removal starts, then check `status` again. Linux needs the user's crontab and a running cron service. Windows needs Task Scheduler. Client trust settings remain unchanged.
