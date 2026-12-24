"use strict";
const { createApp, nextTick } = Vue;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const terminal = (s) => ["done", "failed", "cancelled"].includes(s);
const app = createApp({
  data: () => ({
    me: null,
    username: "",
    password: "",
    register: false,
    invite: "",
    busy: false,
    toast: "",
    modal: "",
    current: "",
    newpw: "",
    nav: false,
    page: "工作台",
    ws: {},
    sessions: [],
    sid: "",
    rid: "",
    runs: [],
    rename: "",
    tab: 0,
    show: false,
    files: [],
    draft: "",
    weights: "",
    focus: "all",
    recipient: "",
    snap: null,
    filter: "",
    inbox: [],
    opened: null,
    question: "",
    feedback: "",
    inFilter: "全部",
    lib: null,
    modelId: "",
    skillId: "",
    section: "模型库",
    testing: false,
    testNote: "",
    edit: {},
    tick: 0,
    serial: 0,
    uploadKey: "",
  }),
  computed: {
    admin() {
      return this.me?.role === "admin";
    },
    work() {
      return this.page === "工作台";
    },
    session() {
      return this.sessions.find((s) => s.id === this.sid);
    },
    run() {
      return this.runs.find((x) => x.id === this.rid);
    },
    plan() {
      return this.run?.plan;
    },
    report() {
      return this.run?.result;
    },
    previous() {
      return this.runs
        .slice(0, this.runs.indexOf(this.run))
        .reverse()
        .find((r) => r.result)?.result;
    },
    delta() {
      const old = this.previous.findings.map((x) => x.code),
        now = this.report.findings.map((x) => x.code);
      return [...new Set(old.filter((x) => !now.includes(x)))]
        .map((k) => this.previous.findings.find((f) => f.code === k).title + "，本轮未检出。")
        .join("");
    },
    ended() {
      return !this.run || terminal(this.run.state);
    },
    working() {
      return !this.ended && !["planned", "paused", "clarify"].includes(this.run.state);
    },
    progress() {
      const n = this.plan?.steps?.length || 3;
      return this.report
        ? n
        : ["model", "clarify"].includes(this.run.state)
          ? n - 1
          : this.run.state === "audit"
            ? 1
            : 0;
    },
    waiting() {
      return this.run?.messages.some((m) => !terminal(m.state));
    },
    placeholder() {
      return this.files.length
        ? "填写本轮审查要求（可选）"
        : this.run?.state === "planned"
          ? "输入修改意见，或确认计划…"
          : this.run?.state === "clarify"
            ? "请先选择上方的计算口径"
            : this.report
              ? "追问证据，或添加新一轮材料…"
              : this.ended
                ? "添加论文或数据，描述审查目标…"
                : "审查中…";
    },
    canSend() {
      return this.files.length
        ? this.ended
        : !!this.draft.trim() && !this.waiting && (this.ended || this.run?.state === "planned");
    },
    pending() {
      return this.inbox.filter((x) => x.state === "待复核").length;
    },
    incoming() {
      return this.inbox.filter((x) => this.inFilter === "全部" || x.state === this.inFilter);
    },
    filtered() {
      return this.sessions.filter(
        (s) =>
          s.name.toLowerCase().includes(this.filter.toLowerCase()) &&
          (this.page !== "我的报告" || s.completed),
      );
    },
    models() {
      return this.lib?.profiles.filter((x) => x.kind === "model") || [];
    },
    skills() {
      return this.lib?.profiles.filter((x) => x.kind === "skill") || [];
    },
    isModel() {
      return this.section === "模型库";
    },
    spec() {
      return this.edit.spec;
    },
    verified() {
      return this.lib?.verified.includes(this.modelId + ":" + this.skillId);
    },
    activePair() {
      const a = this.lib?.history[0];
      return a?.model_id === this.modelId && a?.skill_id === this.skillId;
    },
  },
  methods: {
    async api(path, body, method, headers = {}) {
      const options = {
        method: method || (body ? "POST" : "GET"),
        headers: { "X-Facutality": "1", ...headers },
      };
      if (body instanceof FormData) options.body = body;
      else if (body) {
        options.body = JSON.stringify(body);
        options.headers["Content-Type"] = "application/json";
      }
      const res = await fetch("/v1/" + path, options);
      if (res.status === 401 && this.me) {
        location.reload();
        throw Error("登录已过期");
      }
      const obj = await res.json().catch(() => ({}));
      if (!res.ok) throw Error(obj.detail || "请求失败 · " + res.status);
      return obj;
    },
    hint(s) {
      clearTimeout(this.timer);
      this.toast = s;
      this.timer = setTimeout(() => (this.toast = ""), 4200);
    },
    async lock(fn) {
      if (this.busy) return;
      this.busy = true;
      try {
        await fn();
      } finally {
        this.busy = false;
      }
    },
    time: (t) =>
      new Date(t * 1000).toLocaleString("zh-CN", {
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }),
    state: (s) =>
      ({
        planned: "待确认",
        planning: "规划中",
        queued: "排队中",
        running: "准备中",
        audit: "复算中",
        model: "解读中",
        clarify: "待确认口径",
        paused: "已暂停",
        done: "已完成",
        failed: "失败",
        cancelled: "已取消",
      })[s],
    scopeName: (s) => ({ all: "综合审查", average: "均值复算", statistic: "统计检验" })[s],
    summary(r) {
      const f = r.findings[0];
      const avg = r.findings.find((x) => x.comparison)?.comparison,
        stat = r.findings.some((x) => x.code === "statistic");
      if (avg && r.findings.length === 2 && stat && !r.partial && r.basis === "用户确认等权")
        return (
          "等权均值为 " +
          avg.recomputed +
          "，与原表 " +
          avg.reported +
          " 相差 " +
          +Math.abs(avg.reported - avg.recomputed).toFixed(8) +
          "。论文中的 p 值也需核对。"
        );
      return (
        (f
          ? f.observation +
            (r.findings.length > 1 ? " 另有 " + (r.findings.length - 1) + " 项线索。" : "")
          : "本轮未发现可复算的差异，请查看检查范围。") +
        (r.partial ? " 部分检查或模型解读未完成。" : "")
      );
    },
    async login() {
      await this.lock(async () => {
        await this.api("login", {
          name: this.username,
          password: this.password,
          invite: this.register ? this.invite : "",
        });
        this.password = "";
        this.invite = "";
        await this.init();
      });
    },
    async logout() {
      await this.api("logout", {});
      location.reload();
    },
    async change() {
      await this.api("password", { current: this.current, new: this.newpw });
      location.reload();
    },
    async init() {
      this.me = await this.api("me");
      await this.refresh();
      clearInterval(this.loop);
      this.loop = setInterval(() => this.poll().catch(() => {}), 1600);
    },
    async refresh() {
      const [s, w, i] = await Promise.all([
        this.api("sessions"),
        this.api("workspace"),
        this.admin ? this.api("inbox") : [],
      ]);
      this.sessions = s;
      this.ws = w;
      this.inbox = i;
    },
    async poll() {
      if (this.busy || this.polling || document.hidden) return;
      this.polling = true;
      try {
        const periodic = ++this.tick % 6 === 0;
        if (periodic) await this.refresh();
        if (this.work && this.sid && (periodic || this.working || this.waiting)) {
          const active = this.working || this.waiting;
          const old = this.run?.feedback;
          await this.loadRuns();
          if (this.run?.feedback && this.run.feedback !== old) this.bottom();
          if (active && !this.working && !this.waiting) {
            this.bottom();
            await this.refresh();
          }
        }
        if (this.opened?.questions.some((x) => !terminal(x.state)))
          await this.openSub(this.opened, true);
      } finally {
        this.polling = false;
      }
    },
    async go(page) {
      if (page === "复核收件箱") this.inbox = [];
      this.nav = false;
      this.show = false;
      this.page = page;
      this.opened = null;
      this.filter = "";
      this.modal = "";
      await this.refresh();
      if (["审查配置", "成员管理"].includes(page)) await this.library(true);
    },
    async enter(id = "", latestReport = false) {
      this.serial++;
      this.sid = id;
      this.rid = "";
      this.runs = [];
      this.page = "工作台";
      this.opened = null;
      this.modal = "";
      this.nav = false;
      this.resetRound();
      if (id) await this.loadRuns(true);
      if (latestReport) {
        this.rid = [...this.runs].reverse().find((r) => r.result)?.id || this.rid;
        this.show = true;
      }
      this.bottom();
    },
    async loadRuns(latest = false) {
      const sid = this.sid,
        n = ++this.serial;
      const data = await this.api("sessions/" + sid + "/reports");
      if (n !== this.serial || this.sid !== sid) return;
      this.runs = data;
      if (latest || !this.rid) this.rid = data.at(-1)?.id || "";
    },
    resetRound() {
      this.show = false;
      this.tab = 0;
      this.draft = "";
      this.files = [];
      this.weights = "";
      this.uploadKey = "";
      this.bottom();
    },
    bottom() {
      nextTick(() => {
        const e = this.$refs.feed;
        if (e) e.scrollTop = e.scrollHeight;
      });
    },
    async saveSession(archived) {
      await this.api(
        "sessions/" + this.sid,
        { archived, name: this.modal ? this.rename : this.session.name },
        "PATCH",
      );
      this.modal = "";
      await this.refresh();
      if (archived) await this.enter();
    },
    add(list) {
      if (!this.ended) return this.hint("请先结束当前审查");
      const all = [...this.files, ...list];
      if (all.length > 10 || all.reduce((n, f) => n + f.size, 0) > 52428800)
        return this.hint("最多 10 份，共 50 MB");
      if (all.some((f) => !f.size || !/\.(csv|pdf|xlsx|tsv)$/i.test(f.name)))
        return this.hint("请添加非空的 PDF、CSV、TSV 或 XLSX 文件");
      this.files = all;
      this.uploadKey = "";
    },
    async send() {
      if (!this.canSend) return;
      if (!this.files.length && this.run?.state === "planned")
        return this.action("revise", { goal: this.draft });
      if (!this.files.length && !this.report) return this.$refs.file.click();
      await this.lock(async () => {
        if (this.files.length) {
          if (!this.sid) {
            const s = await this.api("sessions", {});
            this.sid = s.id;
          }
          const fd = new FormData();
          this.files.forEach((f) => fd.append("files", f));
          fd.append("goal", this.draft);
          fd.append("revision", this.ws.rev);
          this.uploadKey ||= Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
          const r = await this.api("sessions/" + this.sid + "/batches", fd, "POST", {
            "Idempotency-Key": this.uploadKey,
          });
          this.rid = r.id;
          this.resetRound();
        } else {
          await this.api("runs/" + this.rid + "/questions", { question: this.draft });
          this.draft = "";
        }
        await this.loadRuns();
        this.bottom();
        await this.refresh();
      });
    },
    async action(action, data = {}) {
      await this.lock(async () => {
        await this.api("runs/" + this.rid + "/action", { action, ...data });
        this.modal = "";
        this.draft = "";
        await this.loadRuns();
        this.bottom();
      });
    },
    weighted() {
      let weights = this.weights
        .trim()
        .split(/[,，\s]+/)
        .map(Number);
      if (
        weights.length !== this.plan.n ||
        weights.some((n) => !Number.isFinite(n) || n < 0) ||
        !weights.some((n) => n > 0)
      )
        return this.hint("请按分项顺序填写有效权重");
      return this.action("answer", { basis: "weighted", weights });
    },
    async cancelRun() {
      if (!confirm("取消本轮审查？")) return;
      await this.api("runs/" + this.rid + "/cancel", {});
      await this.loadRuns();
    },
    async preview(id) {
      this.recipient = id || this.ws.recipients[0].id;
      this.snap = null;
      const body = { job_id: this.rid, recipient: this.recipient },
        snap = await this.api("submissions/preview", body);
      if (this.rid === body.job_id && this.recipient === body.recipient) {
        this.snap = snap;
        this.modal = "确认提交";
      }
    },
    async submit() {
      await this.lock(async () => {
        await this.api("submissions", {
          job_id: this.rid,
          recipient: this.recipient,
          digest: this.snap.digest,
        });
        this.modal = "";
        await this.loadRuns();
        await this.refresh();
        this.hint("报告已提交");
      });
    },
    async withdraw() {
      await this.api("submissions/" + this.run.submission, null, "DELETE");
      await this.loadRuns();
      await this.refresh();
    },
    download(r) {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(r, null, 2)], { type: "application/json" }));
      a.download = "facutality-审查报告.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    },
    async openSub(s, reload = false) {
      const row = await this.api("submissions/" + s.id + "/open", {});
      if (this.page !== "复核收件箱" || (reload && this.opened?.id !== s.id)) return;
      this.opened = { ...row, name: s.name };
      if (!reload) {
        this.question = "";
        this.feedback = "";
        document.querySelector(".page")?.scrollTo(0, 0);
      }
    },
    async review(state) {
      await this.lock(async () => {
        const s = this.opened;
        await this.api("submissions/" + s.id + "/reviews", { state, feedback: this.feedback });
        await this.openSub(s);
        await this.refresh();
        this.hint("已发送复核意见");
      });
    },
    async ask() {
      await this.lock(async () => {
        const s = this.opened;
        await this.api("submissions/" + s.id + "/questions", { question: this.question });
        this.question = "";
        await this.openSub(s, true);
      });
    },
    async library(reset = false) {
      this.lib = await this.api("library");
      if (reset) this.choose(this.lib.history[0]);
    },
    choose(h) {
      this.modelId = h.model_id || this.models[0].id;
      this.skillId = h.skill_id || this.skills[0].id;
      this.testNote = "";
      document.querySelector(".page")?.scrollTo(0, 0);
    },
    pair() {
      return { model_id: this.modelId, skill_id: this.skillId, version: this.lib.version };
    },
    async testPair() {
      this.testing = true;
      this.testNote = "正在核对合成样例和模型响应…";
      const pair = this.pair();
      try {
        const { id } = await this.api("library/test", pair);
        for (let i = 0; i < 330; i++) {
          await sleep(1300);
          const r = await this.api("runs/" + id);
          if (!terminal(r.state)) continue;
          await this.library();
          this.testNote =
            pair.model_id !== this.modelId || pair.skill_id !== this.skillId
              ? "已完成上一组合的试跑"
              : r.result
                ? "试跑通过 · 检出均值差异 · " +
                  (r.result.response_mode || "离线") +
                  "\n" +
                  r.result.interpretation.slice(0, 280)
                : r.note;
          return;
        }
        this.testNote = "试跑仍在进行，请稍后刷新";
      } catch (e) {
        this.testNote = e.message;
      } finally {
        this.testing = false;
      }
    },
    async activate() {
      await this.lock(async () => {
        await this.api("library/activate", this.pair());
        await this.library(true);
        await this.refresh();
        this.hint("已对新审查生效");
      });
    },
    editProfile(p) {
      this.edit = {
        source: p?.id || "",
        key: "",
        name: p ? p.name + " 副本" : "",
        spec: JSON.parse(JSON.stringify((p || (this.isModel ? this.models[0] : this.skills[0])).spec)),
      };
      if (!p && this.isModel)
        Object.assign(this.edit.spec, {
          model: "",
          url: "",
          protocol: "chat",
          no_thinking: false,
          limit: 8192,
        });
      this.modal = this.isModel ? "模型配置" : "Skill 配置";
    },
    protocol() {
      this.spec.auth = this.spec.protocol === "messages" ? "api_key" : "bearer";
      this.spec.no_thinking = false;
      this.spec.token_field = "max_tokens";
    },
    async saveProfile() {
      await this.lock(async () => {
        const r = await this.api("library", this.edit);
        this.edit = {};
        this.modal = "";
        await this.library();
        if (this.isModel) this.modelId = r.id;
        else this.skillId = r.id;
        this.testNote = "";
        document.querySelector(".page")?.scrollTo(0, 0);
        this.hint("已保存，请试跑新组合");
      });
    },
    async member(m, role, disabled) {
      try {
        if (confirm("确认更改 " + m.name + " 的权限？该账号需重新登录。"))
          await this.api("members/" + m.id, { role, disabled: !!disabled }, "PATCH");
      } finally {
        await this.library();
      }
    },
    async resetInvite() {
      if (confirm("更换后原邀请码立即失效，继续吗？")) {
        await this.api("settings/invite", {});
        await this.library();
      }
    },
  },
  mounted() {
    this.init().catch((e) => {
      if (e.message !== "请登录") this.hint(e.message);
    });
  },
});
app.component("ic", {
  props: ["n"],
  computed: {
    svg() {
      return icons[this.n] || "";
    },
  },
  template: '<span aria-hidden="true" class="iconbox" v-html="svg"></span>',
});
app.component("audit-report", { props: ["r"], template: "#report" });
app.config.errorHandler = (err, vm) => {
  vm?.$root?.hint?.(err.message || "操作失败");
  console.error(err.message);
};
app.mount("#root");
