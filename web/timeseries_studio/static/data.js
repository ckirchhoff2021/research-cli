/* =========================================================
 * TimesFM Studio · 内置样例与提示词
 * 公式在 app.js 的公式引擎里求值（t / noise / season）
 * ========================================================= */

const FREQS = [
  { v: "h", t: "小时", delta: "小时" },
  { v: "D", t: "日", delta: "序列每点 = 1 天" },
  { v: "W", t: "周", delta: "序列每点 = 1 周" },
  { v: "M", t: "月", delta: "序列每点 = 1 月（按日历月）", month: true },
];

const DEFAULT_FORMULA = "100 + 0.3*t + season(7, 12) + noise(4)";

const AI_EXAMPLES = [
  "一条有缓慢上升趋势、7 天周期、带随机波动的日订单量",
  "周末销量明显更高的便利店日销售额，有轻微上升趋势",
  "每小时访问流量：24 小时周期，白天高夜里低，带噪声",
  "股价随机游走，轻微上涨漂移，波动较大",
  "月航空客流：长期增长 + 年周期，旺季峰值随趋势变大",
  "一条先平稳、在第 100 步突然抬升到新平台的工业传感器数据",
];

const SAMPLES = [
  {
    id: "sales", icon: "🛒", name: "日销量（趋势+周周期）",
    desc: "线性增长 + 7 天主周期 + 半周谐波 + 噪声，150 天",
    series: [{
      name: "日销量", freq: "D", formula: "120 + 0.8*t + season(7,18) + season(3.5,5) + noise(6)",
      length: 150,
    }],
  },
  {
    id: "traffic", icon: "🚦", name: "小时流量（日内周期）",
    desc: "24 小时主周期 + 周内 168 点周期 + 噪声，两周数据",
    series: [{
      name: "小时流量", freq: "h", formula: "50 + season(24,18) + season(12,6) + season(168,8) + noise(3.5)",
      length: 336,
    }],
  },
  {
    id: "multi", icon: "📊", name: "三条商品销量（多序列）",
    desc: "趋势 / 周期形态各不相同，适合批量预测横向对比",
    series: [
      { name: "商品A·稳定增长", freq: "D", formula: "80 + 0.6*t + season(7,10) + noise(5)", length: 150 },
      { name: "商品B·周期波动", freq: "D", formula: "200 + season(7,35) + season(3.5,8) + noise(8)", length: 150 },
      { name: "商品C·见顶回落", freq: "D", formula: "60 + 1.1*t - 0.006*t*t + season(7,8) + noise(4)", length: 150 },
    ],
  },
    {
    id: "air", icon: "✈️", name: "月度航空客流",
    desc: "旺季峰值随趋势增大（乘法季节效应），12 年 144 个月",
    series: [{
      name: "航空客流", freq: "M",
      formula: "105 + 1.35*t + season(12,22)*(1+t/150) + season(6,5)*(1+t/220) + noise(3.5)",
      length: 144,
    }],
  },
  {
    id: "temp", icon: "🌡️", name: "城市气温（年周期）",
    desc: "365 天年周期 + 天气噪声，400 天",
    series: [{
      name: "日均气温℃", freq: "D", formula: "16 + season(365,11) + noise(2.2)",
      length: 400,
    }],
  },
  {
    id: "stock", icon: "📈", name: "股价随机游走",
    desc: "几何随机游走，无法靠公式生成，直接模拟 180 个点",
    series: [{ name: "某股票价格", freq: "D", randomWalk: true, length: 180, start: 100, drift: 0.0008, vol: 0.018 }],
  },
  {
    id: "sensor", icon: "⚙️", name: "传感器阶跃+毛刺",
    desc: "平台值在 t=100 处抬升 + 偶发异常毛刺，检验异常敏感性",
    series: [{
      name: "传感器读数", freq: "h",
      formula: "50 + 8*(t>=100) + season(24,2) + noise(0.8) + 6*((t-17)*(t-17)<4) + 6*((t-133)*(t-133)<4)",
      length: 200,
    }],
  },
];

/* CSV 解析 / 外部真值支持的分隔符与演示 */
const CSV_HINT = "支持 CSV / TSV：第一列可选日期，其余数值列各成为一条序列";
