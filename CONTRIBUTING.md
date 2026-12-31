# 参与映序开发

欢迎提交修复、测试、文档和剪辑功能改进。提出问题或讨论想法可以直接使用 [Issues](https://github.com/hongjiahao371-pixel/yingxu-ai-workbench/issues)。准备提交代码或文档时，请先阅读[贡献者协议 1.0](CLA.md)。

## 报告问题

写明映序版本、Windows 版本、复现步骤、预期结果和实际结果。预览问题可补充显卡、编码、分辨率、帧率、时间线位置及代理模式。优先使用自制测试片和最小复现工程。

请先清理日志中的令牌、用户名、内网地址、账号和本机路径。不要上传客户原片、未获授权的截图、真实账单、完整数据库或备份。公开仓库中的提交邮箱也会公开，可以使用 [GitHub 提供的隐私邮箱](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)。

## 准备与验证

1. Fork 仓库，从最新的 `main` 创建分支。按 [README](README.md) 准备 Python、FFmpeg 和前端依赖。用独立测试目录验证数据迁移、清理和恢复。
2. 每个 PR 聚焦一个问题。新增原创源码文件可在语言允许的位置添加 `SPDX-License-Identifier: MPL-2.0`。保留现有版权和许可声明，不给第三方文件换许可。
3. 按改动范围选择测试。在 Windows 仓库根目录、已激活的 Python 环境下，可以使用以下命令。

| 改动 | 检查命令 |
| --- | --- |
| 后端 | `python -B -X utf8 -m pytest -q tests -p no:cacheprovider` |
| 磁盘清理与备份 | `python -B -X utf8 -m pytest -q tests/test_cleanup611.py tests/test_vault61.py` |
| 前端 | `npm.cmd --prefix frontend test` 和 `npm.cmd --prefix frontend run build` |
| 文档 | 检查相对链接、命令和界面名称。只改文档可以说明未运行程序测试。 |

4. 提交前查看 `git diff --cached` 和 `git status --short`。不要提交 `data/`、模型权重、依赖目录、个人配置或渲染缓存。
5. 在 PR 里描述改动、验证结果及未测部分。引入依赖或素材时，请列出来源、版本、许可及改动。使用 AI 生成了实质性代码或素材时，请简述人工复核方式。勾选[贡献者协议](CLA.md)确认项，或在 PR 中按协议回复。

**维护者合入前**请核对授权确认、第三方声明和测试结果。对分支命名、图标和产品宣传有疑问时，参阅[品牌使用规范](BRAND.md)。如变更了随包分发的前端组件，请同步更新[许可声明](licenses/frontend-notices.txt)，并按 README 重新验证安装包。
