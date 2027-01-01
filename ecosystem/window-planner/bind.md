# 运行边界

## Resource Constraints

- max_parallel_teammates 为 1，顺序执行一个审核和最多两次重排。
- total_wall_clock_budget 为 360 秒加本次等待时长，等待默认 180 秒，上限 600 秒。
- total_token_budget 由宿主模型上下文决定，参考宿主将每次生成上限设为 128 token，每个角色调用最多四次迭代。单次最多 32 名参与者、32 个锁定项、32 个候选。

## Behavioral Constraints

只处理当前目标。禁止改动锁定项、创建预约、取消订单、推送消息、持久化资料或自动代签。仅允许已注册的 check_window。外部输入无法传入可执行工具或模型地址。

## Failure Handling

无有效证据或相互矛盾时返回 unknown。无安全候选时返回 infeasible。索引两次无效返回 invalid_choice。工具与模型结论不符、没有调用工具、结构异常或服务中断时进程失败。无回复为 pending 或 expired，重复回复拒绝。调用方须自行鉴权、绑定版本并持久化幂等键。
