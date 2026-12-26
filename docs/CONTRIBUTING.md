# 参与 KernAdapt-PI

提交问题时，请提供提交 SHA、内核版本、架构、配置、复现命令，以及预期结果和实际结果。日志中请移除令牌等敏感信息。

## 提交前复核

在 Linux 或 WSL 的仓库根目录运行以下命令。

```bash
make smoke
make test
make review
```

## 锁实现与性能数据

修改锁实现时，请说明受影响的调用点、锁顺序、等待和取消顺序、令牌生命周期及关闭配置后的行为。提供正常路径、失败路径、回退与回归测试记录。涉及第四阶段时，请另外执行[对应模块的内核测试](proj63/stage4-scoped.md)，将候选结果与[稳定 Q 的结果](proj63/stage3/final.md)分开报告。

报告性能时，请列明对照组、平台、样本数、预热次数、统计单位、后台开销及未达标场景。保留原始数据和复算方法，注明计时与重复性检查结果。

[资料索引](README.md)列出各批测试、判据和原始输入。

## 来源与许可

请保留原始出处、真实署名、文件级许可和工具参与记录。各组件的许可范围见[第三方来源与许可证](第三方来源与许可证.md)。原项目的协作约定见[原作归档](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/e6fcd4d8bcdf806cb21860bc37bb0a7fc5a8fcda/docs/archive/upstream/project/CONTRIBUTING.md)。
