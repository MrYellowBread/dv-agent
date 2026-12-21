# 记忆提案与复核

动作均由主 Agent 调用。子 Agent 按原有方式返回事实、建议、失败条件和证据位置。

1. memory propose 保存 observed 原始观察或 candidate 提案。使用 summary、module、kind、source、task_id、actor、evidence 描述内容和出处。versions 保存 RTL、TB、环境等适用版本，source_ids 绑定文档版本，scope 补充适用范围。重复提交相同记录返回原 ID。memory import 的 paths 接收工作区 Markdown 产物路径列表，记录文件摘要和前 512 个字符，保留原件。
2. memory verify 传入 id、不同于作者的 actor、复核依据 reason 和 evidence 列表。原提案和复核均需至少一处可解析证据，如 trace.log:12、trace.log#L12、非空文件路径或已登记来源 dma_spec#4.2。仅提供无法核验的波形定位时先保留线索，补存本地摘录后重新提案。宿主负责确认复核人独立、证据语义正确。主控检查身份标识、文件摘要、行号、章节、适用版本和冲突。
3. 对互斥结论填写相同 claim。相同模块下结论摘要不同会触发 disputed。出现反例也可用 memory invalidate 附 state 为 disputed、actor、reason 和 evidence。人工裁决后传 confirmed 为 true，先将不成立的记录标为 invalidated，再复核保留项。用已验证的新结论替代旧结论时，在 invalidate 中指定 state 为 superseded 和 replacement 为新 ID。
4. memory search 使用 module、query、kind、versions 过滤。默认隐藏历史失效项。传 include_history 为 true 可检查 stale 标记和争议记录。memory history 按 id 追踪原始提案、复核、反例和替代。检索时应提供当前版本，未提供的版本无法比较。
5. memory share 仅对当前有效的 verified 项生效，需 id、人工批准者 actor 和 confirmed 为 true。批准前核对摘要和范围中是否含项目私密信息。返回的 snapshot 不含原始证据文件，不会自动发送。其他项目用 memory search 传入该快照仅得到 external_hint，不入库。校验和可检测意外改动，来源真实性由接收方确认。
