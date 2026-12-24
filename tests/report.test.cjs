const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const markdownit = require("../web/vendor/markdown-it.min.js");
const {index} = vm.runInNewContext(
  fs.readFileSync(__dirname + "/../web/report.js", "utf8") + "\nReports",
  {markdownit},
);
const one = [{alias:"01.pdf"}];
const pages = [1, 2, 3].map(page => ({file: "01.pdf", page}));
const report = {
  coverage: {pages}, findings:[{id:"M001", title:"evidence", anchors:[
    {...pages[1],rects:[[0.1,0.1,0.2,0.2]]}, {...pages[2],rects:[]}
  ]}],
};

test("link known issue IDs and explicit page references only", () => {
  const result = index({...report, formal:
    "**M001** and F234, 第 1/2 页, p.3, 第 42 页, `第 1 页`\n\n~~~\n第 2 页\n~~~"
  }, one);
  assert.deepEqual(Array.from(result.anchors, a=>a.page),[2,3,1,2,3]);
  assert.equal(result.findings.get("M001")[0].rects.length,1);
  assert.equal(result.findings.has("F234"),false);
  assert.equal(index(report, []).anchors.length,0);
});
test("never infer the file from a partially shared set", () => {
  const multi = {...report, coverage:{pages:[...pages,{file:"02.pdf",page:2}]},
    formal:"第 2 页\n\n02.pdf 第 2 页\n\n01.pdf 第 3 页"};
  const refs = index(multi, one).anchors.filter(a=>a.kind==="cite");
  assert.deepEqual(Array.from(refs, a=>a.page),[3]);
});
