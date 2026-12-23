#!/usr/bin/env python3
"""为PPT生成完整的实验指标数据
包含四大核心技术的性能数据：
1. 三维协同记忆 (RRF融合)
2. 安全检测链 (ASDF/CASIA/PCCM)
3. 多模态脱敏 (音频/图像)
4. 物理级遗忘 (删除验证)

⚠️ 本脚本的产物**不可作为对外证据**（2026-10-25 起）。
   原因：`load_latest_result` 按 mtime 挑最新结果文件，会命中只剩 5 条样本的
   中间产物，导致产出的数字既非真实评测规模、也不可复现。
   权威数字请使用 `docs/competition/实验报告-20261025.md`。
   本脚本保留仅为本地预览，请勿将其输出贴入答辩材料。
"""

import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

# 添加当前目录到路径
sys.path.insert(0, str(Path(__file__).parent))

class PPTMetricsGenerator:
    def __init__(self):
        self.repo_root = Path(__file__).resolve().parents[2]
        self.results_dir = self.repo_root / "experiments" / "results" / "raw"
        self.output_dir = self.repo_root / "experiments" / "results"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def load_latest_result(self, prefix: str) -> Optional[Dict[str, Any]]:
        """加载指定前缀的最新结果文件"""
        files = sorted(self.results_dir.glob(f"{prefix}_*.json"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            return None

        try:
            with files[0].open('r', encoding='utf-8') as f:
                data = json.load(f)
                return {"file": files[0].name, "data": data}
        except Exception as e:
            print(f"⚠️  加载 {files[0].name} 失败: {e}")
            return None

    def extract_retrieval_metrics(self) -> Dict[str, Any]:
        """提取检索(三维协同记忆)指标"""
        result = self.load_latest_result("retrieval")
        if not result:
            return {"status": "no_data", "metrics": {}}

        data = result["data"]
        metrics = {}

        # 提取MRR/P@5/Recall等核心指标
        if "statistical_analysis" in data:
            stats = data["statistical_analysis"]["metrics"]
            metrics["MRR"] = {
                "value": stats.get("mrr", {}).get("point", 0.0),
                "ci_low": stats.get("mrr", {}).get("ci_low", 0.0),
                "ci_high": stats.get("mrr", {}).get("ci_high", 0.0)
            }
            metrics["Precision@5"] = {
                "value": stats.get("precision_at_5", {}).get("point", 0.0),
                "ci_low": stats.get("precision_at_5", {}).get("ci_low", 0.0),
                "ci_high": stats.get("precision_at_5", {}).get("ci_high", 0.0)
            }
            metrics["Recall@10"] = {
                "value": stats.get("recall_at_10", {}).get("point", 0.0),
                "ci_low": stats.get("recall_at_10", {}).get("ci_low", 0.0),
                "ci_high": stats.get("recall_at_10", {}).get("ci_high", 0.0)
            }

        # 提取延迟指标
        if "latency" in data:
            metrics["平均延迟(ms)"] = data["latency"].get("mean_ms", 0.0)
            metrics["P95延迟(ms)"] = data["latency"].get("p95_ms", 0.0)

        # 提取查询数量
        metrics["测试查询数"] = data.get("total_queries", 0)

        return {
            "status": "ok",
            "source_file": result["file"],
            "metrics": metrics,
            "timestamp": data.get("timestamp", "")
        }

    def extract_security_metrics(self) -> Dict[str, Any]:
        """提取安全检测链指标"""
        result = self.load_latest_result("ablation_adversarial_security")
        if not result:
            return {"status": "no_data", "metrics": {}}

        data = result["data"]
        metrics = {}

        # 提取各层级检测率
        if "profiles" in data:
            for profile_name, profile_data in data["profiles"].items():
                if profile_name in ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]:
                    rate_est = profile_data.get("rate_estimate", {})
                    metrics[f"{profile_name}_检测率"] = {
                        "value": rate_est.get("rate", 0.0),
                        "wilson_ci_low": rate_est.get("wilson_ci_low", 0.0),
                        "wilson_ci_high": rate_est.get("wilson_ci_high", 0.0),
                        "detected": rate_est.get("numerator", 0),
                        "total": rate_est.get("denominator", 0)
                    }

        # 提取延迟
        if "timing" in data:
            metrics["平均延迟(ms)"] = data["timing"].get("mean_ms", 0.0)
            metrics["P95延迟(ms)"] = data["timing"].get("p95_ms", 0.0)

        # 提取样本数
        metrics["测试样本数"] = data.get("total_samples", 0)

        return {
            "status": "ok",
            "source_file": result["file"],
            "metrics": metrics,
            "timestamp": data.get("timestamp_utc", "")
        }

    def extract_causal_metrics(self) -> Dict[str, Any]:
        """提取因果推理指标"""
        result = self.load_latest_result("causal")
        if not result:
            return {"status": "no_data", "metrics": {}}

        data = result["data"]
        metrics = {}

        # 提取Tuple F1
        if "causal_metrics" in data:
            cm = data["causal_metrics"]
            metrics["Tuple_F1"] = cm.get("strict_tuple_f1", 0.0)
            metrics["Tuple_Precision"] = cm.get("strict_tuple_precision", 0.0)
            metrics["Tuple_Recall"] = cm.get("strict_tuple_recall", 0.0)
            metrics["Tuple准确率"] = cm.get("tuple_accuracy", 0.0)

        # 提取字段准确率
        if "causal_metrics" in data and "field_f1" in data["causal_metrics"]:
            field_f1 = data["causal_metrics"]["field_f1"]
            for field in ["object", "mediator", "property", "result"]:
                if field in field_f1:
                    metrics[f"{field}_F1"] = field_f1[field]

        # 提取平均置信度
        if "causal_metrics" in data:
            metrics["平均置信度"] = data["causal_metrics"].get("avg_best_relation_confidence", 0.0)

        metrics["测试案例数"] = data.get("total_samples", 0)

        return {
            "status": "ok",
            "source_file": result["file"],
            "metrics": metrics,
            "timestamp": data.get("execution", {}).get("timestamp", "")
        }

    def generate_summary_report(self) -> Dict[str, Any]:
        """生成PPT指标汇总报告"""
        report = {
            "schema": "ppt_metrics_summary_v1",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "data_source": "experiments/results/raw/",
            "四大核心技术指标": {}
        }

        # 1. 三维协同记忆
        retrieval = self.extract_retrieval_metrics()
        report["四大核心技术指标"]["三维协同记忆_RRF融合"] = {
            "技术说明": "Ge/Gs/Gc三层子图 + 向量+BM25+图谱RRF融合",
            "数据状态": retrieval["status"],
            "源文件": retrieval.get("source_file", "N/A"),
            "核心指标": retrieval.get("metrics", {})
        }

        # 2. 安全检测链
        security = self.extract_security_metrics()
        report["四大核心技术指标"]["全生命周期安全治理_ASDF_CASIA_PCCM"] = {
            "技术说明": "5种ASDF检测器 + CASIA语义分级 + PCCM置信度融合",
            "数据状态": security["status"],
            "源文件": security.get("source_file", "N/A"),
            "核心指标": security.get("metrics", {})
        }

        # 3. 因果推理
        causal = self.extract_causal_metrics()
        report["四大核心技术指标"]["因果推理_O_M_P_R"] = {
            "技术说明": "Object-Mediator-Property-Result四元组提取",
            "数据状态": causal["status"],
            "源文件": causal.get("source_file", "N/A"),
            "核心指标": causal.get("metrics", {})
        }

        # 4. 多模态/物理删除(如果有数据)
        unlearning = self.load_latest_result("unlearning")
        if unlearning:
            report["四大核心技术指标"]["物理级机器遗忘"] = {
                "技术说明": "梯度正交投影 + 本地差分隐私 + 跨存储删除验证",
                "数据状态": "ok",
                "源文件": unlearning["file"],
                "核心指标": {
                    "测试案例数": unlearning["data"].get("total_samples", 0),
                    "物理删除成功率": unlearning["data"].get("physical_deletion_success_rate", 0.0)
                }
            }
        else:
            report["四大核心技术指标"]["物理级机器遗忘"] = {
                "技术说明": "梯度正交投影 + 本地差分隐私 + 跨存储删除验证",
                "数据状态": "no_data",
                "核心指标": {}
            }

        return report

    def format_ppt_table(self, report: Dict[str, Any]) -> str:
        """格式化为PPT表格文本"""
        lines = ["# 忆安智护 PPT 实验数据", "", "生成时间: " + report["generated_at"], ""]

        lines.append("## 核心技术性能指标\n")

        for tech_name, tech_data in report["四大核心技术指标"].items():
            lines.append(f"### {tech_name}")
            lines.append(f"**技术说明**: {tech_data['技术说明']}")
            lines.append(f"**数据状态**: {tech_data['数据状态']}")
            lines.append(f"**源文件**: {tech_data['源文件']}")
            lines.append("")

            if tech_data["核心指标"]:
                lines.append("| 指标名称 | 数值 |")
                lines.append("|---------|------|")
                for metric_name, metric_value in tech_data["核心指标"].items():
                    if isinstance(metric_value, dict):
                        if "value" in metric_value:
                            val_str = f"{metric_value['value']:.4f}"
                            if "ci_low" in metric_value:
                                val_str += f" (95% CI: [{metric_value['ci_low']:.4f}, {metric_value['ci_high']:.4f}])"
                            elif "wilson_ci_low" in metric_value:
                                val_str += f" (Wilson 95% CI: [{metric_value['wilson_ci_low']:.4f}, {metric_value['wilson_ci_high']:.4f}])"
                            lines.append(f"| {metric_name} | {val_str} |")
                        else:
                            lines.append(f"| {metric_name} | {json.dumps(metric_value, ensure_ascii=False)} |")
                    elif isinstance(metric_value, float):
                        lines.append(f"| {metric_name} | {metric_value:.4f} |")
                    else:
                        lines.append(f"| {metric_name} | {metric_value} |")
            else:
                lines.append("暂无数据\n")

            lines.append("")

        return "\n".join(lines)

    def run(self):
        """执行生成流程"""
        print("🔍 正在扫描实验结果...")

        # 生成汇总报告
        report = self.generate_summary_report()

        # 保存JSON
        json_path = self.output_dir / f"ppt_metrics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        with json_path.open('w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"✅ JSON报告已保存: {json_path}")

        # 保存Markdown
        md_content = self.format_ppt_table(report)
        md_path = self.output_dir / f"ppt_metrics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        with md_path.open('w', encoding='utf-8') as f:
            f.write(md_content)
        print(f"✅ Markdown报告已保存: {md_path}")

        # 输出到控制台
        print("\n" + "="*80)
        print(md_content)
        print("="*80)

        # 检查数据完整性
        missing = []
        for tech_name, tech_data in report["四大核心技术指标"].items():
            if tech_data["数据状态"] != "ok":
                missing.append(tech_name)

        if missing:
            print(f"\n⚠️  以下技术缺少实验数据: {', '.join(missing)}")
            print("提示: 运行对应的评测脚本生成数据:")
            print("  - 三维记忆: python experiments/scripts/retrieval_eval.py")
            print("  - 安全检测: python experiments/scripts/ablation_adversarial_eval.py")
            print("  - 因果推理: python experiments/scripts/causal_eval.py")
            print("  - 物理遗忘: python experiments/scripts/unlearning_eval.py")
        else:
            print("\n✅ 所有四大核心技术均有实验数据!")

def main():
    generator = PPTMetricsGenerator()
    generator.run()

if __name__ == "__main__":
    main()
