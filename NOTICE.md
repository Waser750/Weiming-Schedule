# 使用与第三方说明

本项目是独立的本地日程工具，未获得任何学校、邮件服务商或社交平台的官方背书。名称和站点地址用于说明兼容对象。示例人物、课程、社团与事项均为虚构。用户通过自己的账号取得的资料并不随项目公开。

- 界面包含 Lucide 图标，部分图标源于 Feather。版权声明和许可全文位于 [frontend/LICENSE-lucide.txt](frontend/LICENSE-lucide.txt)，分发时须一并保留。
- PDF 查看使用浏览器提供的阅读器。仓库不含第三方聊天数据库工具、安装包、模型权重、微信客户端或浏览器文件。
- `collectors/wechat_db.py` 的密钥提取思路参考了 [wcdb-key-tool](https://github.com/TANGandXUE/wcdb-key-tool)（MIT，Copyright (c) 2025 CloudDreamAI / TANGandXUE，许可全文见 [third_party/LICENSE-wcdb-key-tool.txt](third_party/LICENSE-wcdb-key-tool.txt)），图片容器与 wxgf 处理参考了 [chatlog v0.0.31](https://github.com/sjzar/chatlog)（Apache-2.0，提交 a7162bca，许可全文见 [third_party/LICENSE-chatlog.txt](third_party/LICENSE-chatlog.txt)）的公开算法。仅作独立重写，已保留相应归属声明与许可文本；上述许可不替代平台授权。
- 本项目原创代码以 [MIT 许可证](LICENSE) 发布（Copyright (c) 2026 Waser750）。第三方组件另有各自许可，详见下文及 [third_party/](third_party/)。
- 请遵守所属机构的规定与各服务的使用条款，只在获准范围内采集、处理或分享信息。

## 第三方许可范围

仓库内随附两份第三方许可全文：[wcdb-key-tool 的 MIT](third_party/LICENSE-wcdb-key-tool.txt) 与 [chatlog 的 Apache-2.0](third_party/LICENSE-chatlog.txt)，另含 [Lucide 的 ISC 和 Feather 的 MIT](frontend/LICENSE-lucide.txt)。按 Apache-2.0 第 4 条，相关归属说明与修改说明见本节及 `collectors/wechat_db.py`、`collectors/direct.py` 头部注释。下列项目由使用者按需单独安装，表中版本或链接是核对时的参考，实际使用以安装版本的授权文件为准。

| 项目 | 用途 | 核对许可 |
| --- | --- | --- |
| [pypdf 7.4.2](https://pypi.org/project/pypdf/7.4.2/) | PDF 文字 | BSD-3-Clause |
| [Pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/) | 图片读取 | MIT-CMU |
| [cryptography](https://pypi.org/project/cryptography/) | 本机微信数据库与图片解密 | Apache-2.0 或 BSD-3-Clause |
| [rapidocr-onnxruntime 1.4.4](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/) | 图中文字 | Apache-2.0 |
| [ONNX Runtime 1.32.0](https://pypi.org/project/onnxruntime/1.32.0/) | 推理运行时 | MIT |
| [zxing-cpp 3.2.2](https://pypi.org/project/zxing-cpp/3.2.2/) | 二维码 | Apache-2.0 |
| [Playwright](https://github.com/microsoft/playwright/blob/main/LICENSE) | 教学网浏览与网页测试 | Apache-2.0 |

以上未覆盖所有间接依赖、模型数据、浏览器组件及系统软件。若改为随包提供依赖或二进制文件，请重新审查对应版本的许可、署名和再分发要求。第三方代码许可不授予访问、复制或传播平台内容的权利，也不代表平台许可自动化。
