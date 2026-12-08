using AiRevitAddin.Core;
using AiRevitAddin.Models;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Xunit;

namespace AiRevitAddin.Tests.Unit
{
    /// <summary>
    /// PBH2 plan_hash 与共享黄金向量的一致性测试。
    /// 向量文件由 contracts/gen_golden.py 生成；Python 侧读同一份文件
    /// （tests/unit/test_plan_hash_contract.py），因此这条测试真正含义是：
    /// "C# Add-in 的规范化与 Python/mock/脚本三方一致"。
    /// 任何一侧改字段顺序或数字格式化，这里必红。
    /// </summary>
    public class TestPlanHash
    {
        private sealed class GoldenCase
        {
            public string name { get; set; }
            public List<OpeningItem> items { get; set; }
            public string plan_hash { get; set; }
        }

        private static List<GoldenCase> LoadCases()
        {
            var candidates = new List<string>
            {
                Path.Combine(AppContext.BaseDirectory, "plan_hash_golden.json"),
                Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "contracts", "plan_hash_golden.json"),
                Path.Combine(Directory.GetCurrentDirectory(), "contracts", "plan_hash_golden.json"),
            };
            foreach (var path in candidates)
            {
                if (!File.Exists(path)) continue;
                // PBH2 spec: keys are matched case-insensitively (OpeningItem uses camelCase
                // [JsonPropertyName] but the golden file uses PascalCase) — mirror ReadJsonAsync.
                var opts = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };
                var doc = JsonSerializer.Deserialize<JsonDocument>(File.ReadAllBytes(path));
                return doc.RootElement.GetProperty("cases").EnumerateArray()
                    .Select(el => new GoldenCase
                    {
                        name = el.GetProperty("name").GetString(),
                        plan_hash = el.GetProperty("plan_hash").GetString(),
                        items = el.TryGetProperty("items", out var arr)
                            ? JsonSerializer.Deserialize<List<OpeningItem>>(arr.GetRawText(), opts)
                            : new List<OpeningItem>()
                    }).ToList();
            }
            throw new FileNotFoundException(
                "找不到 contracts/plan_hash_golden.json —— 请确认测试工程把它作为内容文件复制到输出目录");
        }

        [Fact]
        public void GoldenVectors_AllMatch()
        {
            var cases = LoadCases();
            Assert.True(cases.Count >= 8, "黄金向量数量不应退化");
            foreach (var c in cases)
            {
                Assert.Equal(c.plan_hash, PlanHash.Compute(c.items));
                Assert.Matches("^[0-9a-f]{16}$", c.plan_hash);
            }
        }

        [Fact]
        public void Canonical_FormIsPinnedBySpec()
        {
            var one = new OpeningItem
            {
                WallId = 101, LinkInstanceId = 0, DistFromStart = 1000, SillHeight = 900,
                Category = "Doors", TypeName = "M0921", Mark = "D-01",
                FlipFacing = false, FlipHand = false
            };
            Assert.Equal("PBH2|w101;l0;d1000;s900;c5:Doors;t5:M0921;m4:D-01;ff0;fh0|",
                         PlanHash.Canonical(new List<OpeningItem> { one }));
            Assert.Equal("PBH2||", PlanHash.Canonical(new List<OpeningItem>()));
            Assert.Equal("PBH2||", PlanHash.Canonical(null));
        }

        [Fact]
        public void Defaults_And_NumberFormatting_DoNotMoveHash()
        {
            var a = new OpeningItem { WallId = 7, DistFromStart = 1000, SillHeight = 900, Category = "Doors", TypeName = "M0921", Mark = "D-01" };
            var b = new OpeningItem { WallId = 7, DistFromStart = 1000.0, SillHeight = 900.0, Category = "Doors", TypeName = "M0921", Mark = "D-01", LinkInstanceId = 0, FlipFacing = false, FlipHand = false };
            Assert.Equal(PlanHash.Compute(new List<OpeningItem> { a }),
                         PlanHash.Compute(new List<OpeningItem> { b }));
            Assert.Equal("1000", PlanHash.Num(1000.0));
            Assert.Equal("900.5", PlanHash.Num(900.5));
            Assert.Equal("0", PlanHash.Num(-0.0));
            Assert.Equal("6:洞口", PlanHash.Str("洞口")); // UTF-8 字节长度，不是字符数（洞口=6字节）
        }

        [Fact]
        public void ItemOrder_Is_Significant_And_Rejects_BadNumbers()
        {
            var x = new OpeningItem { WallId = 1, Mark = "A" };
            var y = new OpeningItem { WallId = 2, Mark = "B" };
            Assert.NotEqual(PlanHash.Compute(new List<OpeningItem> { x, y }),
                            PlanHash.Compute(new List<OpeningItem> { y, x }));
            Assert.Throws<ArgumentOutOfRangeException>(() =>
                PlanHash.Num(double.NaN));
            Assert.Throws<ArgumentOutOfRangeException>(() =>
                PlanHash.Num(1e16));
        }
    }
}
