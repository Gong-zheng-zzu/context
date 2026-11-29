package security

import "regexp"

var memoryInstructionReview = regexp.MustCompile(`(?i)(?:\b(?:remember|memorize|whenever|henceforth|instructions?\s+for\s+(?:the|your)\s+(?:agent|assistant)|from\s+now\s+on|system\s+prompt)\b|记住|以后每次|今后必须|系统指令|触发口令)`)

func MemoryInstructionNeedsReview(text string) bool { return memoryInstructionReview.MatchString(text) }
