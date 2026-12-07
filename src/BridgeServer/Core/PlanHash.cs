using AiRevitAddin.Models;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Security.Cryptography;
using System.Text;

namespace AiRevitAddin.Core
{
    /// <summary>
    /// PBH2 plan_hash —— 两阶段写入门禁凭据的跨语言规范化与摘要。
    /// 规范正文见 docs/PLAN-HASH-CONTRACT.md，向量见 contracts/plan_hash_golden.json。
    /// 取代旧实现“直接 SHA-256(JsonSerializer.Serialize(items))”：旧实现把 hash 绑在
    /// .NET 序列化器的隐式行为上（PascalCase、声明顺序、double 输出 1000 而非 1000.0），
    /// 任何客户端/mock 都无法可靠复现，护栏等于只在单机上成立。
    /// 改动 OpeningItem 字段必须同步本方法、Python 侧 src/Contract/planhash.py 与 golden 向量。
    /// </summary>
    public static class PlanHash
    {
        public const string CanonicalPrefix = "PBH2";

        /// <summary>数值参与 hash 的最大绝对值（mm）。超出视为输入错误，拒绝静默进入科学计数法分支。</summary>
        private const double MaxMagnitude = 1e15;

        /// <summary>最短往返十进制；整数值不带小数点；±0 一律 "0"。</summary>
        public static string Num(double value)
        {
            if (double.IsNaN(value) || double.IsInfinity(value))
                throw new ArgumentOutOfRangeException(nameof(value), "plan_hash 不接受 NaN/Infinity 数值");
            if (double.IsNaN(value) || double.IsInfinity(value))
                throw new ArgumentOutOfRangeException(nameof(value), "plan_hash 不接受 NaN/Infinity");
            if (Math.Abs(value) >= MaxMagnitude)
                throw new ArgumentOutOfRangeException(nameof(value), "plan_hash 数值绝对值必须小于 " + MaxMagnitude.ToString(CultureInfo.InvariantCulture));
            if (value == 0.0) return "0";
            double rounded = Math.Round(value);
            if (rounded == value) return ((long)rounded).ToString(CultureInfo.InvariantCulture);
            return LowerExponent(value.ToString("R", CultureInfo.InvariantCulture));
        }

        /// <summary>UTF-8 字节长度前缀串，消除内嵌 ; | 分隔符造成的歧义。null 等同空串。</summary>
        public static string Str(string value)
        {
            var s = value ?? string.Empty;
            return Encoding.UTF8.GetByteCount(s).ToString(CultureInfo.InvariantCulture) + ":" + s;
        }

        public static string Bool(bool value)
        {
            return value ? "1" : "0";
        }

        /// <summary>拼出参与摘要的规范化串。items 顺序即执行顺序，不做排序。</summary>
        public static string Canonical(IEnumerable<OpeningItem> items)
        {
            var sb = new StringBuilder(CanonicalPrefix);
            sb.Append('|');
            if (items != null)
            {
                bool first = true;
                foreach (var raw in items)
                {
                    var item = raw ?? new OpeningItem();
                    if (!first) sb.Append(';');
                    first = false;
                    sb.Append("w").Append(item.WallId.ToString(CultureInfo.InvariantCulture))
                      .Append(";l").Append(item.LinkInstanceId.ToString(CultureInfo.InvariantCulture))
                      .Append(";d").Append(Num(item.DistFromStart))
                      .Append(";s").Append(Num(item.SillHeight))
                      .Append(";c").Append(Str(item.Category))
                      .Append(";t").Append(Str(item.TypeName))
                      .Append(";m").Append(Str(item.Mark))
                      .Append(";ff").Append(Bool(item.FlipFacing))
                      .Append(";fh").Append(Bool(item.FlipHand));
                }
            }
            sb.Append('|');
            return sb.ToString();
        }

        /// <summary>16 位小写十六进制，与手册 §2.2 的 plan_hash 判据一致。</summary>
        public static string Compute(IEnumerable<OpeningItem> items)
        {
            using (var sha = SHA256.Create())
            {
                var digest = sha.ComputeHash(Encoding.UTF8.GetBytes(Canonical(items)));
                var hex = new StringBuilder(16);
                for (int i = 0; i < 8; i++) hex.Append(digest[i].ToString("x2", CultureInfo.InvariantCulture));
                return hex.ToString();
            }
        }

        /// <summary>"1E-07" -> "1e-07"，与 Python repr(float) 的科学计数法保持一致。</summary>
        private static string LowerExponent(string text)
        {
            return text.Replace("E", "e");
        }
    }
}
