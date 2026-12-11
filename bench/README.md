# 验货性能基准

这些脚本用十二张周四取货桌的数据集复现性能要求：接驳定案后逐张查完十二张
取货证算一轮，连续三十轮，至少二十九轮须在 30 毫秒内完成。

- `verify_rounds.py`：逐轮打印 `dispatch.invoke("verify-furniture-permit", ...)`
  的延迟，并给出中位数、最大值与达标轮数。
- `concurrent_reads.py`：四个线程并发验货，验证只读连接池在
  `ThreadingHTTPServer` 场景下的正确性与延迟。
- `baseline.py` / `baseline_dispatch.py` / `profile_*.py`：优化前的基线与
  分部件开销剖析（保留用于回归对比）。

运行（只读标准库，用 `-I` 隔离环境）：

```sh
python3 -I bench/verify_rounds.py
```
