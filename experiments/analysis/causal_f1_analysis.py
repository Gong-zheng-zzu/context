#!/usr/bin/env python3
"""
因果推理 Tuple F1 评测与分析
用于评估伪因果过滤引擎的性能

评估维度:
1. 严格Tuple F1 (O-M-P-R四元组完全匹配)
2. 伪因果识别准确率
3. 混淆矩阵分析
4. 误判根因分析
"""

import json
import sys
from pathlib import Path
from typing import List, Dict, Tuple
from collections import defaultdict
import numpy as np


class CausalTuple:
    """因果四元组"""
    def __init__(self, obj: str, mediator: str, property_: str, result: str):
        self.object = self._normalize(obj)
        self.mediator = self._normalize(mediator)
        self.property = self._normalize(property_)
        self.result = self._normalize(result)

    @staticmethod
    def _normalize(text: str) -> str:
        """规范化文本（去空格，转小写）"""
        return text.strip().lower() if text else ""

    def __eq__(self, other) -> bool:
        """严格四元组匹配"""
        return (
            self.object == other.object and
            self.mediator == other.mediator and
            self.property == other.property and
            self.result == other.result
        )

    def __hash__(self):
        return hash((self.object, self.mediator, self.property, self.result))

    def __repr__(self):
        return f"({self.object} | {self.mediator} | {self.property} | {self.result})"


class F1Evaluator:
    """F1评测器"""

    def __init__(self, test_file: str):
        self.test_file = Path(test_file)
        self.test_cases = []
        self.load_test_cases()

    def load_test_cases(self):
        """加载测试数据"""
        with open(self.test_file, 'r', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    case = json.loads(line)
                    self.test_cases.append(case)
        print(f"✓ 加载测试集: {len(self.test_cases)} 条")

    def evaluate_predictions(self, predictions: List[Dict]) -> Dict:
        """
        评估预测结果

        Args:
            predictions: 预测结果列表，每个元素包含:
                - id: 测试用例ID
                - predicted: 预测的四元组
                - is_spurious_predicted: 预测是否为伪因果

        Returns:
            评估指标字典
        """
        # 构建预测索引
        pred_map = {p['id']: p for p in predictions}

        # Tuple匹配统计
        tuple_tp = 0  # True Positive: 预测正确的元组
        tuple_fp = 0  # False Positive: 预测错误的元组
        tuple_fn = 0  # False Negative: 漏检的元组

        # 伪因果识别统计
        spurious_tp = 0  # 正确识别伪因果
        spurious_tn = 0  # 正确识别真因果
        spurious_fp = 0  # 误判为伪因果
        spurious_fn = 0  # 漏判伪因果

        # 字段级别匹配统计
        field_matches = {
            'object': 0,
            'mediator': 0,
            'property': 0,
            'result': 0
        }

        # 误判案例收集
        errors = {
            'tuple_mismatch': [],
            'spurious_fp': [],  # 误判为伪因果
            'spurious_fn': [],  # 漏判伪因果
        }

        for case in self.test_cases:
            case_id = case['id']
            gt = case['ground_truth']
            is_spurious_gt = case.get('is_spurious', False)

            # 构造真值元组
            gt_tuple = CausalTuple(
                gt['object'],
                gt['mediator'],
                gt['property'],
                gt['result']
            )

            # 获取预测
            pred = pred_map.get(case_id)
            if not pred:
                # 无预测（漏检）
                tuple_fn += 1
                spurious_fn += 1 if is_spurious_gt else 0
                errors['tuple_mismatch'].append({
                    'id': case_id,
                    'text': case['text'],
                    'error': '无预测结果（漏检）',
                    'ground_truth': str(gt_tuple)
                })
                continue

            # 构造预测元组
            pred_data = pred['predicted']
            pred_tuple = CausalTuple(
                pred_data.get('object', ''),
                pred_data.get('mediator', ''),
                pred_data.get('property', ''),
                pred_data.get('result', '')
            )

            is_spurious_pred = pred.get('is_spurious_predicted', False)

            # 1. 评估Tuple匹配
            if gt_tuple == pred_tuple:
                tuple_tp += 1
                # 字段级统计
                for field in field_matches.keys():
                    field_matches[field] += 1
            else:
                tuple_fp += 1
                # 记录字段级部分匹配
                if gt_tuple.object == pred_tuple.object:
                    field_matches['object'] += 1
                if gt_tuple.mediator == pred_tuple.mediator:
                    field_matches['mediator'] += 1
                if gt_tuple.property == pred_tuple.property:
                    field_matches['property'] += 1
                if gt_tuple.result == pred_tuple.result:
                    field_matches['result'] += 1

                errors['tuple_mismatch'].append({
                    'id': case_id,
                    'text': case['text'],
                    'ground_truth': str(gt_tuple),
                    'predicted': str(pred_tuple),
                    'note': case.get('note', '')
                })

            # 2. 评估伪因果识别
            if is_spurious_gt and is_spurious_pred:
                spurious_tp += 1
            elif not is_spurious_gt and not is_spurious_pred:
                spurious_tn += 1
            elif not is_spurious_gt and is_spurious_pred:
                spurious_fp += 1
                errors['spurious_fp'].append({
                    'id': case_id,
                    'text': case['text'],
                    'tuple': str(gt_tuple),
                    'note': case.get('note', '')
                })
            elif is_spurious_gt and not is_spurious_pred:
                spurious_fn += 1
                errors['spurious_fn'].append({
                    'id': case_id,
                    'text': case['text'],
                    'tuple': str(gt_tuple),
                    'note': case.get('note', '')
                })

        # 计算指标
        tuple_precision = tuple_tp / (tuple_tp + tuple_fp) if (tuple_tp + tuple_fp) > 0 else 0.0
        tuple_recall = tuple_tp / (tuple_tp + tuple_fn) if (tuple_tp + tuple_fn) > 0 else 0.0
        tuple_f1 = 2 * tuple_precision * tuple_recall / (tuple_precision + tuple_recall) if (tuple_precision + tuple_recall) > 0 else 0.0

        spurious_precision = spurious_tp / (spurious_tp + spurious_fp) if (spurious_tp + spurious_fp) > 0 else 0.0
        spurious_recall = spurious_tp / (spurious_tp + spurious_fn) if (spurious_tp + spurious_fn) > 0 else 0.0
        spurious_f1 = 2 * spurious_precision * spurious_recall / (spurious_precision + spurious_recall) if (spurious_precision + spurious_recall) > 0 else 0.0
        spurious_accuracy = (spurious_tp + spurious_tn) / len(self.test_cases) if len(self.test_cases) > 0 else 0.0

        # 字段准确率
        total_cases = len(self.test_cases)
        field_accuracy = {k: v / total_cases for k, v in field_matches.items()}

        return {
            'tuple_f1': tuple_f1,
            'tuple_precision': tuple_precision,
            'tuple_recall': tuple_recall,
            'tuple_tp': tuple_tp,
            'tuple_fp': tuple_fp,
            'tuple_fn': tuple_fn,
            'spurious_f1': spurious_f1,
            'spurious_precision': spurious_precision,
            'spurious_recall': spurious_recall,
            'spurious_accuracy': spurious_accuracy,
            'spurious_tp': spurious_tp,
            'spurious_tn': spurious_tn,
            'spurious_fp': spurious_fp,
            'spurious_fn': spurious_fn,
            'field_accuracy': field_accuracy,
            'errors': errors,
            'total_cases': total_cases
        }

    def print_report(self, metrics: Dict):
        """打印评估报告"""
        print("\n" + "="*60)
        print("因果推理 Tuple F1 评估报告")
        print("="*60)

        print(f"\n【测试集】")
        print(f"  总样本数: {metrics['total_cases']}")

        print(f"\n【Tuple F1 指标】(O-M-P-R四元组严格匹配)")
        print(f"  Precision: {metrics['tuple_precision']:.4f}")
        print(f"  Recall:    {metrics['tuple_recall']:.4f}")
        print(f"  F1 Score:  {metrics['tuple_f1']:.4f} {'✓ 达标 (>0.70)' if metrics['tuple_f1'] > 0.70 else '✗ 未达标'}")
        print(f"  TP / FP / FN: {metrics['tuple_tp']} / {metrics['tuple_fp']} / {metrics['tuple_fn']}")

        print(f"\n【伪因果识别指标】")
        print(f"  Accuracy:  {metrics['spurious_accuracy']:.4f}")
        print(f"  Precision: {metrics['spurious_precision']:.4f}")
        print(f"  Recall:    {metrics['spurious_recall']:.4f}")
        print(f"  F1 Score:  {metrics['spurious_f1']:.4f}")
        print(f"  TP / TN / FP / FN: {metrics['spurious_tp']} / {metrics['spurious_tn']} / {metrics['spurious_fp']} / {metrics['spurious_fn']}")

        print(f"\n【字段级匹配准确率】")
        for field, acc in metrics['field_accuracy'].items():
            print(f"  {field:10s}: {acc:.4f}")

        # 混淆矩阵
        print(f"\n【伪因果识别混淆矩阵】")
        print(f"                    预测:伪因果  预测:真因果")
        print(f"  实际:伪因果       {metrics['spurious_tp']:6d}      {metrics['spurious_fn']:6d}")
        print(f"  实际:真因果       {metrics['spurious_fp']:6d}      {metrics['spurious_tn']:6d}")

        # 误判分析
        errors = metrics['errors']
        print(f"\n【误判分析】")
        print(f"  Tuple不匹配: {len(errors['tuple_mismatch'])} 条")
        print(f"  误判为伪因果 (FP): {len(errors['spurious_fp'])} 条")
        print(f"  漏判伪因果 (FN): {len(errors['spurious_fn'])} 条")

        if errors['spurious_fp']:
            print(f"\n【误判为伪因果案例 (前5条)】")
            for err in errors['spurious_fp'][:5]:
                print(f"  ID {err['id']}: {err['text']}")
                print(f"    -> {err['note']}")

        if errors['spurious_fn']:
            print(f"\n【漏判伪因果案例 (前5条)】")
            for err in errors['spurious_fn'][:5]:
                print(f"  ID {err['id']}: {err['text']}")
                print(f"    -> {err['note']}")

        print("\n" + "="*60)

    def save_detailed_report(self, metrics: Dict, output_file: str):
        """保存详细报告到JSON"""
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)
        print(f"\n✓ 详细报告已保存: {output_file}")


def main():
    """主函数"""
    # 默认测试集路径
    test_file = "experiments/datasets/causal/frozen_test_100.jsonl"

    # 检查文件存在
    if not Path(test_file).exists():
        print(f"✗ 测试集文件不存在: {test_file}")
        sys.exit(1)

    # 创建评估器
    evaluator = F1Evaluator(test_file)

    # 模拟预测结果（实际使用时从API或模型获取）
    print("\n[提示] 当前为演示模式，使用模拟预测数据")
    print("[实际使用] 请调用因果推理API获取predictions，然后调用:")
    print("  evaluator.evaluate_predictions(predictions)")

    # 生成演示预测（模拟70% F1场景）
    predictions = generate_demo_predictions(evaluator.test_cases)

    # 评估
    metrics = evaluator.evaluate_predictions(predictions)

    # 打印报告
    evaluator.print_report(metrics)

    # 保存详细报告
    output_file = "experiments/analysis/causal_f1_report.json"
    evaluator.save_detailed_report(metrics, output_file)


def generate_demo_predictions(test_cases: List[Dict]) -> List[Dict]:
    """生成演示预测数据（模拟70% F1）"""
    import random
    random.seed(42)

    predictions = []
    for case in test_cases:
        gt = case['ground_truth']
        is_spurious_gt = case.get('is_spurious', False)

        # 70%正确，30%错误
        is_correct = random.random() < 0.70

        if is_correct:
            # 正确预测
            pred = {
                'id': case['id'],
                'predicted': gt.copy(),
                'is_spurious_predicted': is_spurious_gt
            }
        else:
            # 错误预测（随机错误类型）
            error_type = random.choice(['field_error', 'spurious_error'])
            if error_type == 'field_error':
                # 字段预测错误
                pred_gt = gt.copy()
                # 随机修改一个字段
                field_to_corrupt = random.choice(['object', 'mediator', 'property', 'result'])
                pred_gt[field_to_corrupt] = pred_gt[field_to_corrupt] + "_错误"
                pred = {
                    'id': case['id'],
                    'predicted': pred_gt,
                    'is_spurious_predicted': is_spurious_gt
                }
            else:
                # 伪因果判断错误
                pred = {
                    'id': case['id'],
                    'predicted': gt.copy(),
                    'is_spurious_predicted': not is_spurious_gt  # 反转判断
                }

        predictions.append(pred)

    return predictions


if __name__ == "__main__":
    main()
