import { useState } from "react";
import { createRoot } from "react-dom/client";
import { GapPanel, type GapView } from "../src/gaps/GapPanel";
import { ApiError } from "../src/api";
import "../src/style.css";
// UI-only development sample based on public D08 admission notes. Not a D01 fixture.
const initial: GapView = {
  id: "traffic-dates",
  revision: 1,
  stage: "intake",
  question: "当前 Traffic 数据与论文描述的日期范围不同，是否继续？",
  impact: "数据身份尚未确认，无法据此开始正式复现。相关训练保持暂停。",
  evidence: [
    {
      label: "D08 准入记录 ADMISSION v1.0.0",
      detail:
        "论文描述 2015–2016；现有 CSV 日期为 2016-07-01 02:00 至 2018-07-02 01:00。",
    },
  ],
  options: [
    {
      id: "provide",
      label: "补传可核验材料",
      description: "提供正确数据或解释时间范围差异的证据。",
      impact: "继续校验数据身份；材料通过之前不进入正式训练。",
      requiresMaterial: true,
      requiresAcknowledgement: false,
    },
    {
      id: "alternative",
      label: "将当前数据用于替代实验",
      description: "明确承认当前数据不是已确认的论文数据。",
      impact: "后续结果仅用于替代或诊断实验，不构成对原论文结果的正式复现。",
      requiresMaterial: false,
      requiresAcknowledgement: true,
    },
  ],
};
function Preview() {
  const [gap, setGap] = useState(initial),
    [done, setDone] = useState(false),
    [count, setCount] = useState(0);
  return (
    <main className="auth" style={{ maxWidth: 820 }}>
      <p className="notice">
        D06 界面组件样例 · 未连接 D01 新增契约，不代表真实任务运行
      </p>
      {done ? (
        <p role="status">模拟恢复 · 已保存 1 次决定</p>
      ) : (
        <GapPanel
          gap={gap}
          draftKey="d06-ui-preview"
          onDownload={async () => {}}
          onRefresh={async () => {
            setGap({ ...gap, revision: 2 });
          }}
          onResolve={async () => {
            setCount((n) => n + 1);
            if (
              new URLSearchParams(location.search).has("conflict") &&
              gap.revision === 1
            )
              throw new ApiError(409, { message: "conflict" });
            await new Promise((r) => setTimeout(r, 250));
            setDone(true);
          }}
        />
      )}
      <p data-testid="submit-count">逻辑提交次数：{count}</p>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Preview />);
