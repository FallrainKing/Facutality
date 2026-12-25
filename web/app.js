"use strict";
const { createApp, nextTick } = Vue;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const terminal = (s) => ["done", "failed", "cancelled"].includes(s);
const app = createApp({
  mixins: [navigation],
  data: () => ({
    me: null,
    readerOn: localStorage.getItem("facReader") !== "off",
    autoReader: localStorage.getItem("facReader") !== "off",
    quick: false,
    sessionFilter: "全部",
    sharePdf: false,
    shareData: false,
    shareSerial: 0,
    resetToken: location.hash.startsWith("#reset=")
      ? location.hash.slice(7)
      : "",
    resetLink: "",
    newUser: "",
    memberFilter: "",
    memberRole: "全部用户",
    prefs: "",
    prefQuery: "",
    dialogSession: null,
    apiPick: "",
    skillPicks: [],
    picker: "",
    pickerQuery: "",
    editingId: "",
    autoBudget: false,
    maxStages: true,
    pendingDelete: null,
    bulk: [],
    skillUploads: [],
    exportIds: [],
    density: localStorage.getItem("facDensity") || "标准",
    sendKey: localStorage.getItem("facSend") || "Enter",
    targetName: "",
    newConfirm: "",
    createAndUse: false,
    tools: [
      "read_page",
      "read_paper",
      "search_paper",
      "extract_tables",
      "extract_figures",
      "compare_images",
      "verify_statistics",
      "inspect_evidence",
    ],
    toolNames: [
      "读取页码",
      "读取章节",
      "原文搜索",
      "查找表格",
      "定位插图",
      "读取图片比对",
      "核对统计及均值",
      "查阅证据",
    ],
    lastProbe: null,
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
    doctorLog: {},
    edit: {},
    tick: 0,
    serial: 0,
    uploadKey: "",
  }),
  watch: {
    "edit.spec.limit"(value) {
      if (this.maxStages && this.modal === "模型配置" && this.spec)
        Object.assign(this.spec, {tool_limit:value, unit_limit:value});
    },
    "edit.spec.model"() {
      if (this.autoBudget && this.modal === "模型配置") this.applyBudget();
    },
    modal(value) {
      if (value !== "模型配置" && this.edit.key) this.edit.key = "";
      if (value !== "载入 Skill") {
        this.skillUploads = [];
        this.bulk = [];
      }
    },
  },
  computed: {
    importCount() {
      return this.bulk.filter((p) => p.checked).length;
    },
    exportSkills() {
      return this.skills.filter((p) => this.exportIds.includes(p.id));
    },
    sourceModel() {
      return this.models.find(p => p.id === this.edit.source);
    },
    reuseKey() {
      const p = this.sourceModel;
      return p?.has_key && ["protocol","auth","url"].every(k => p.spec[k] === this.spec[k]);
    },
    budget() {
      const id = (this.spec?.model || "").toLowerCase().split("/").at(-1);
      // Provider presets. An OpenAI-compatible gateway may impose a lower cap.
      if (/^deepseek-(flash|v4(?:\.1)?-flash|v4-pro)$/.test(id))
        return [1000000, 384000, "DeepSeek"];
      if (/^gpt-5\.4(-pro)?$/.test(id)) return [1050000, 128000, "OpenAI"];
      if (id === "gpt-4.1") return [1047576, 32768, "OpenAI"];
      if (/^claude-(fable-5-2|opus-5-6|sonnet-5-6|haiku-5-5)$/.test(id))
        return [1000000, 128000, "Anthropic"];
      if (id === "gpt-4o") return [128000, 16384, "OpenAI"];
      const prev = id && this.models.find(p => p.spec.url === this.spec?.url &&
        p.spec.model === this.spec.model && p.spec.protocol === this.spec.protocol);
      return prev ? [prev.spec.context, prev.spec.limit, "同一接口的已保存值"] : [131072, 16384, "通用预设"];
    },
    editingDefault() {
      return (
        this.editingId &&
        (this.editingId === this.ws.model_id ||
          this.ws.skill_ids?.includes(this.editingId))
      );
    },
    prefLinks() {
      const entries = [
        ["通用与外观", "SlidersHorizontal", "通用"],
        ["对话", "MessageSquare", "通用"],
        ["账号与安全", "LockKeyhole", "账户"],
      ];
      if (this.admin)
        entries.push(
          ["模型与 API", "Orbit", "审查"],
          ["Skill 库", "Workflow", "审查"],
          ["启用记录", "ListChecks", "审查"],
          ["用户", "Users", "管理"],
          ["操作记录", "FileText", "管理"],
        );
      return entries.filter((x) =>
        (x[0] + x[2]).toLowerCase().includes(this.prefQuery.toLowerCase()),
      );
    },
    custom() {
      return !!(this.apiPick || this.skillPicks.length);
    },
    lockedChoice() {
      if (!this.run || this.ended) return null;
      return this.dialog ? this.run.messages?.at(-1) : this.run;
    },
    baseChoice() {
      if (this.lockedChoice) return this.lockedChoice;
      return !this.files.length && this.report && !this.custom
        ? this.run
        : this.ws;
    },
    selectedApi() {
      if (this.lockedChoice) return this.lockedChoice;
      return (
        this.ws.options?.find(
          (p) => p.kind === "model" && p.id === this.apiPick,
        ) || this.baseChoice
      );
    },
    selectedSkills() {
      if (this.lockedChoice) return [];
      return this.skillPicks.length
        ? this.skillPicks
            .map((id) => this.ws.options?.find((p) => p.id === id))
            .filter(Boolean)
        : [];
    },
    skillTitle() {
      return (
        this.selectedSkills.map((x) => x.name).join(" + ") ||
        this.baseChoice.skill ||
        "Skill"
      );
    },
    modelTitle() {
      return (
        (this.selectedApi.name && this.selectedApi.name+" · "+this.selectedApi.id.slice(0,6)) ||
        (this.selectedApi.display && this.selectedApi.display+" · "+this.selectedApi.model_id?.slice(0,6)) ||
        this.selectedApi.model ||
        "API"
      );
    },
    dialog() {
      return this.run?.kind === "dialog";
    },
    resumeCommand() {
      return this.run?.state === "paused" && /^(?:请)?(?:继续|恢复)(?:审查|审核|运行|执行|核读|跑)?[！。!]*$/.test(this.draft.trim());
    },
    sendLabel() {
      if (this.resumeCommand) return "继续审查";
      if (!this.files.length) return "发送";
      return this.fullAvailable ? "交给 Runner 执行" : "生成计划";
    },
    picks() {
      return (this.ws.options || []).filter(
        (p) =>
          p.kind === this.picker &&
          (p.name + " " + (p.model || ""))
            .toLowerCase()
            .includes(this.pickerQuery.toLowerCase()),
      );
    },
    pdfs() {
      return (
        this.opened?.files ||
        (this.work && this.run?.files) ||
        []
      ).filter((f) => f.alias.endsWith(".pdf"));
    },
    guide() {
      return Vue.markRaw(Reports.index(this.opened?.report || this.report, this.pdfs));
    },
    reading() {
      return !!(this.readerOn && this.pdfs.length);
    },
    members() {
      return (this.lib?.members || []).filter(
        (m) =>
          m.name.toLowerCase().includes(this.memberFilter.toLowerCase()) &&
          {
            全部用户: true,
            管理员: m.role === "admin",
            普通用户: m.role === "user",
            已停用: m.disabled,
          }[this.memberRole],
      );
    },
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
        .map(
          (k) =>
            this.previous.findings.find((f) => f.code === k).title +
            "，本轮未检出。",
        )
        .join("");
    },
    ended() {
      return !this.run || terminal(this.run.state);
    },
    working() {
      return (
        !this.ended &&
        !["planned", "paused", "clarify"].includes(this.run.state)
      );
    },
    waiting() {
      return this.run?.messages.some((m) => !terminal(m.state));
    },
    placeholder() {
      if (this.run?.state === "paused") return "审查已暂停，输入「继续」恢复本轮";
      return this.files.length
        ? "填写本轮审查要求（可选）"
        : this.run?.state === "planned"
          ? "输入修改意见，或确认计划…"
          : this.run?.state === "clarify"
            ? "请先选择上方的计算口径"
            : this.report
              ? "追问证据，或添加新一轮材料…"
              : this.ended
                ? "输入消息，/ 选择 Skill，@ 引用文件，↑ 查看上条消息"
                : "审查中…";
    },
    fullAvailable() {
      return (
        this.selectedApi.mode !== "offline"
      );
    },
    fullMode() {
      return this.fullAvailable && !this.quick;
    },
    canSend() {
      if (this.waiting || this.session?.archived) return false;
      if (this.resumeCommand) return true;
      if (this.files.length) return this.ended;
      return !!this.draft.trim() && (this.ended || this.run?.state === "planned");
    },
    pending() {
      return this.inbox.filter((x) => x.state === "待复核").length;
    },
    incoming() {
      return this.inbox.filter(
        (x) => this.inFilter === "全部" || x.state === this.inFilter,
      );
    },
    filtered() {
      return this.sessions.filter(
        (s) =>
          s.name.toLowerCase().includes(this.filter.toLowerCase()) &&
          {
            全部: true,
            进行中:
              s.pending || ["planned", "paused", "clarify"].includes(s.latest),
            有报告: s.completed,
            已提交: s.sent,
            已归档: s.archived,
          }[this.sessionFilter],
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
      return (
        this.lib?.connected.includes(this.modelId) ||
        this.lib?.verified.includes(this.modelId + ":" + this.skillId)
      );
    },
    activePair() {
      const a = this.lib?.history[0];
      return a?.model_id === this.modelId && a?.skill_id === this.skillId;
    },
  },
  methods: {
    readerPref() {
      localStorage.setItem("facReader", this.autoReader ? "on" : "off");
      this.readerOn = this.autoReader;
    },
    async copyInvite() {
      await navigator.clipboard.writeText(this.lib.invite);
      this.hint("邀请码已复制");
    },
    openPrefs(name = "通用与外观") {
      this.nav = false;
      this.picker = "";
      this.prefQuery = "";
      this.prefs = name;
      this.section = name === "模型与 API" ? "模型库" : name;
      if (this.admin) return this.library(true);
    },
    prefValue(k, v) {
      if (k === "density") {
        this.density = v;
        localStorage.setItem("facDensity", v);
      } else {
        this.sendKey = v;
        localStorage.setItem("facSend", v);
      }
    },
    togglePicker(k) {
      this.picker = this.picker === k ? "" : k;
      this.pickerQuery = "";
      if (this.picker) nextTick(() => this.$refs.pickSearch?.focus());
    },
    clearChoice() {
      this.apiPick = "";
      this.skillPicks = [];
      this.picker = "";
      this.uploadKey = "";
    },
    inheritChoice() {
      if (!this.custom && this.report && !this.files.length) {
        const opts = this.ws.options || [];
        this.apiPick = opts.some((x) => x.id === this.run.model_id)
          ? this.run.model_id
          : "";
        this.skillPicks = (this.run.skill_ids || []).filter((id) =>
          opts.some((x) => x.id === id),
        );
      }
    },
    selectChoice(p) {
      this.inheritChoice();
      if (p.kind === "model") {
        this.apiPick = p.id;
        this.picker = "";
      } else {
        if (this.skillPicks.includes(p.id))
          this.skillPicks = this.skillPicks.filter((x) => x !== p.id);
        else if (this.skillPicks.length >= 8)
          return this.hint("最多选择 8 个 Skill");
        else if (
          this.selectedSkills.length &&
          this.selectedSkills[0].scope !== p.scope
        ) {
          this.skillPicks = [p.id];
          this.hint("审查范围不同，已切换为当前 Skill");
        } else this.skillPicks.push(p.id);
      }
      this.uploadKey = "";
    },
    composerKey(e) {
      if (e.isComposing) return;
      if (
        e.key === "Enter" &&
        !e.shiftKey &&
        ((this.sendKey === "Enter" && !e.ctrlKey && !e.metaKey) ||
          (this.sendKey !== "Enter" && (e.metaKey || e.ctrlKey)))
      ) {
        e.preventDefault();
        this.send();
        return;
      }
      if (e.key === "ArrowUp" && !this.draft) {
        this.draft =
          this.run?.messages.at(-1)?.question || this.plan?.initial || "";
        return;
      }
      if (!this.ended || (this.draft && !/\s$/.test(this.draft))) return;
      if (e.key === "/") {
        e.preventDefault();
        this.togglePicker("skill");
      }
      if (e.key === "@") {
        e.preventDefault();
        if (this.files.length || this.run?.files?.length)
          this.togglePicker("file");
        else this.$refs.file.click();
      }
    },
    async deleteSession() {
      const s = this.dialogSession;
      await this.lock(async () => {
        await this.api("sessions/" + s.id, null, "DELETE");
        this.modal = "";
        this.dialogSession = null;
        if (this.sid === s.id) await this.enter();
        await this.refresh();
        this.hint("会话已删除");
      });
    },
    isDefault(p) {
      return (
        p.id ===
        (p.kind === "model" ? this.ws.model_id : this.ws.skill_ids?.[0])
      );
    },
    async toggleShare(p) {
      await this.lock(async () => {
        await this.api(
          "library/" + p.id + "/visibility",
          { shared: !p.shared },
          "PATCH",
        );
        await this.library();
        await this.refresh();
        this.hint(p.shared ? "已停止共享" : "普通用户现在可以选择此配置");
      });
    },
    async deleteProfile() {
      const p = this.pendingDelete;
      await this.lock(async () => {
        await this.api("library/" + p.id, null, "DELETE");
        this.modal = "";
        await this.library(true);
        await this.refresh();
        this.hint("已删除 " + p.name);
      });
    },
    async loadSkills(e) {
      const files = Array.from(e.target.files);
      e.target.value = "";
      if (!files.length) return;
      if (files.length > 20) return this.hint("每次最多选择 20 个文件");
      if (files.reduce((n, f) => n + f.size, 0) > 50 * 1024 * 1024)
        return this.hint("上传文件合计不能超过 50 MB");
      await this.lock(async () => {
        const form = new FormData();
        files.forEach((f) => form.append("files", f));
        const { items } = await this.api("skills/packages", form);
        if (this.prefs !== "Skill 库") return;
        const used = new Set(this.skills.map((p) => p.name));
        this.bulk = items.map((p, index) => {
          const base = p.name.trim().slice(0, 64) || "Skill";
          let name = base;
          for (let n = 2; used.has(name); ++n) {
            const suffix = " (" + n + ")";
            name = base.slice(0, 64 - suffix.length) + suffix;
          }
          used.add(name);
          return { ...p, index, name, checked: true };
        });
        this.skillUploads = files;
        this.modal = "载入 Skill";
      });
    },
    async importSkills() {
      await this.lock(async () => {
        const items = this.bulk.filter((p) => p.checked)
          .map(({index, name}) => ({index, name: name.trim()}));
        if (!items.length || items.some((p) => !p.name))
          return this.hint("请选择 Skill 并填写名称");
        if (new Set(items.map((p) => p.name)).size !== items.length)
          return this.hint("请为每个 Skill 填写不同的名称");
        const form = new FormData();
        this.skillUploads.forEach((f) => form.append("files", f));
        form.append("selection", JSON.stringify({items}));
        await this.api("skills/packages", form);
        this.modal = "";
        await this.library();
        await this.refresh();
        this.hint("已载入 " + items.length + " 个 Skill，可在对话框选择");
      });
    },
    async downloadSkills(profiles) {
      if (!profiles.length || profiles.length > 20) return this.hint("请选择 1 至 20 个 Skill");
      await this.lock(async () => {
        const blob = await this.api("skills/export", {ids: profiles.map((p) => p.id)}, "POST", {}, true);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        const title = profiles.length === 1 ? profiles[0].name : "facutality-skills";
        link.download = (title.replace(/[^\p{L}\p{N}_-]+/gu, "-") || "skill") + ".zip";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
        if (profiles.length > 1) this.exportIds = [];
      });
    },
    async resetAccount() {
      if (this.newpw !== this.newConfirm) return this.hint("两次密码不一致");
      await this.api("reset", { token: this.resetToken, password: this.newpw });
      this.newpw = "";
      this.newConfirm = "";
      this.resetToken = "";
      this.hint("密码已更新，请重新登录");
    },
    async resetFor(m) {
      if (m && !confirm("为 " + m.name + " 生成重置链接？上次链接将失效。"))
        return;
      const data = await this.api(
        m ? "members/" + m.id + "/reset" : "members",
        m ? {} : { name: this.newUser },
      );
      this.resetLink = location.origin + "/#reset=" + data.token;
      this.targetName = m?.name || this.newUser;
      this.newUser = "";
      this.modal = "一次性密码链接";
      await this.library();
    },
    async copyReset() {
      try {
        await navigator.clipboard.writeText(this.resetLink);
        this.hint("链接已复制");
      } catch {
        this.$refs.resetfield.select();
        this.hint("请复制选中的链接");
      }
    },
    async quote(text) {
      if (this.opened) {
        this.question = text;
        await nextTick();
        document.querySelector('[placeholder="针对报告追问"]')?.focus();
      } else {
        this.show = false;
        this.draft = text;
        await nextTick();
        document.querySelector(".composer textarea")?.focus();
      }
    },
    async focusGuide(a, fromPaper = false) {
      if (!a) return;
      if (!fromPaper) return this.point(a);
      this.tab = 0;
      this.show = true;
      await nextTick();
      const scope = document.querySelector(this.opened ? ".reviewing .sheet" : ".panel .scroll");
      const target = scope?.querySelector('[data-ref="' + CSS.escape(a.id) + '"]');
      if (!target) return;
      const details = target.closest("details");
      if (details) details.open = true;
      target.scrollIntoView({block:"center"});
      target.animate([{backgroundColor:"#ffe7a7"}, {backgroundColor:"transparent"}], 2300);
    },
    reportFilename(ext) {
      const source = this.opened ? "" : (this.run?.files?.[0]?.name || "");
      const title = source.replace(/\.[^.]*$/, "").replace(/[\\/:*?"<>|]/g, "_").slice(0,65) || "Facutality";
      return title + "-审查报告-" + (this.opened?.id || this.rid).slice(0,8) + "." + ext;
    },
    async downloadPDF() {
      const src = this.opened ? "submissions/" + this.opened.id : "runs/" + this.rid;
      const name = this.reportFilename("pdf");
      await this.lock(async () => {
        const pdf = await this.api(src + "/report.pdf", null, "GET", {}, true);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(pdf);
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      });
    },
    async point(a, compare = false) {
      this.readerOn = true;
      await nextTick();
      if (this.$refs.reader) await this.$refs.reader.ready;
      if (this.$refs.reader)
        await (compare
          ? this.$refs.reader.compare(a)
          : this.$refs.reader.locate(a));
    },
    async reuse() {
      if (!this.run) return;
      const job = this.rid;
      const next = [];
      for (const f of this.run.files) {
        const res = await fetch("/v1/papers/" + job + "/" + f.alias);
        if (!res.ok) throw Error("原文不可用");
        next.push(new File([await res.blob()], f.name));
      }
      if (this.rid !== job) return;
      this.inheritChoice();
      this.files = next;
      this.quick = false;
      this.show = false;
      this.uploadKey = "";
      this.draft = "";
      this.hint("已添加原材料，请确认本轮模型和核查要求");
    },
    async grantExtra(data) {
      if (
        !confirm(
          "确认向该报告的接收管理员补充授权" +
            (data ? "全部非 PDF 附件" : "论文原文") +
            "？",
        )
      )
        return;
      await this.api("submissions/" + this.run.submission + "/grant", {
        pdf: !data,
        data,
      });
      await this.loadRuns();
      this.hint("已补充授权");
    },
    usage(rows = []) {
      const good = rows.filter(e => e.reply_chars), metered = good.filter(e => e.input_tokens != null && e.output_tokens != null);
      const total = k => metered.reduce((n,e) => n+e[k],0).toLocaleString();
      return { good:good.length, metered:metered.length, input: total('input_tokens'), output: total('output_tokens'),
        models:[...new Set(good.map(x=>x.returned||"未报告型号"))].join(" / "),
        invalid: rows.filter(x=>x.error==="anchor"||x.error==="short").length,
        reused: rows.filter(x=>x.cached).length,
        held: rows.filter(x=>x.error==="held").length,
        failed: rows.filter(x=>x.call_id&&x.error).length };
    },
    async doctor(p) {
      this.testing = true;
      this.doctorLog[p.id] = "正在隔离环境中检查依赖与内置样例…";
      try {
        const path="library/enable/"+p.id;
        if (p.runtime.enabled) {
          await this.api(path, {});
          this.doctorLog[p.id]="已停用，已入队任务仍使用原快照";
        } else {
          const {id}=await this.api("library/doctor/"+p.id,{});
          let row;
          do {
            await sleep(1000);
            row=await this.api("runs/"+id);
          } while(!terminal(row.state));
          if(!row.result) throw Error(row.note);
          await this.api(path+"?test="+id,{});
          this.doctorLog[p.id]="版本检查通过 · "+row.result.version.slice(0,12)+"\n"+row.result.logs[0].slice(0,440);
        }
        await this.library();
      } catch(e) { this.doctorLog[p.id]=e.message; }
      finally {this.testing=false;}
    },
    async connection(mid = this.modelId) {
      this.testing = true;
      this.testNote = "正在验证模型连接…";
      this.lastProbe = null;
      try {
        const { id } = await this.api("library/probe/" + mid, {});
        for (let i = 0; i < 620; i++) {
          await sleep(1050);
          const r = await this.api("runs/" + id);
          if (!terminal(r.state)) continue;
          if (!r.result) {
            this.testNote = r.note;
            return false;
          }
          const z = r.result,
            info = r.traces.at(-1);
          await this.library();
          this.lastProbe = mid;
          this.testNote =
            (z.cli_completed ? this.executorName(z.executor)+" "+z.cli_version+" · " : "") +
            "随机回显通过 · 配置 "+mid.slice(0,8)+" · 请求 " +
            z.requested +
            " / 返回 " +
            (z.returned || "未提供模型 ID") +
            " · " +
            info.ms +
            " ms\n" +
            (z.identity||"型号匹配")+" · 输入 "+(z.input_tokens??"未提供")+" / 输出 "+(z.output_tokens??"未提供")+" tokens · HTTP "+z.http+
            "\n上游 ID "+(z.request_id||z.response_id||"未提供");
          return true;
        }
        this.testNote = "尚未收到结果，请稍后刷新";
        return false;
      } catch (e) {
        this.testNote = e.message;
        return false;
      } finally {
        this.testing = false;
      }
    },
    async applySelection() {
      await this.lock(async () => {
        const pair = this.pair();
        if (!this.verified) {
          if (
            this.models.find((m) => m.id === pair.model_id)?.spec.protocol ===
            "offline"
          ) {
            await this.testPair();
            if (!this.verified) return;
          } else if (!(await this.connection(pair.model_id))) return;
        }
        if (pair.model_id !== this.modelId || pair.skill_id !== this.skillId)
          return;
        await this.api("library/activate", pair);
        await this.library(true);
        await this.refresh();
        this.hint("新审查已切换为 " + this.ws.model);
      });
    },
    async api(path, body, method, headers = {}, asBlob = false) {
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
      if (asBlob && res.ok) return res.blob();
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
      if (this.busy) return this.hint("正在保存，请稍后再试");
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
        deep: "全文审查中",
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
    scopeName: (s) =>
      ({ all: "综合审查", average: "均值复算", statistic: "统计检验" })[s],
    fileText(value, markdown=false) {
      const files = this.opened?.files ?? (this.work && this.modal !== "确认提交" ? this.run?.files : []);
      return Reports.display(value, files || [], markdown);
    },
    concernCount: Reports.concerns,
    summary(r) {
      if (r.autonomous) return r.skill+" 已交付报告 · "+r.turns+" 轮模型响应 · "+r.session_tools+" 次工具返回";
      if (r.coverage)
        return (
          (r.coverage.blank ? "空白 "+r.coverage.blank+" 页，" : "") + (r.coverage.pending ? "待复核 "+r.coverage.pending+" 页或块，" : "") + "已核读 " +
          r.coverage.read +
          " / " +
          r.coverage.total +
          " 页或数据块，" +
          r.coverage.verified.toLocaleString() +
          " 个字符。" +
          (r.formal ? (r.validated ? "正式报告" : "草稿") + "列出 " + Reports.concerns(r) + " 项问题。" : "") +
          "脚本初筛 " + r.findings.length + " 条线索。"
        );
      const f = r.findings[0];
      const avg = r.findings.find((x) => x.comparison)?.comparison,
        stat = r.findings.some((x) => x.code === "statistic");
      if (
        avg &&
        r.findings.length === 2 &&
        stat &&
        !r.partial &&
        r.basis === "用户确认等权"
      )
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
            (r.findings.length > 1
              ? " 另有 " + (r.findings.length - 1) + " 项线索。"
              : "")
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
      history.replaceState(null, "", "/");
      location.reload();
    },
    async change() {
      await this.api("password", { current: this.current, new: this.newpw });
      location.reload();
    },
    async init() {
      this.me = await this.api("me");
      await this.refresh();
      await this.restorePath();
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
      if (this.ws.rev && this.ws.rev !== w.rev) this.uploadKey = "";
      if (
        this.custom &&
        [this.apiPick, ...this.skillPicks].some(
          (id) => id && !w.options.some((p) => p.id === id),
        )
      ) {
        this.clearChoice();
        this.hint("所选配置已变更，请重新选择");
      }
      this.ws = w;
      this.inbox = i;
    },
    async poll() {
      if (this.busy || this.polling || document.hidden) return;
      this.polling = true;
      try {
        const periodic = ++this.tick % 6 === 0;
        if (periodic) await this.refresh();
        if (
          this.work &&
          this.sid &&
          (periodic || this.working || this.waiting)
        ) {
          const active = this.working || this.waiting;
          const old = this.run?.feedback;
          await this.loadRuns();
          if (this.run?.feedback && this.run.feedback !== old) {
            this.bottom();
            await this.$refs.reader?.reload();
          }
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
      this.readerOn = this.autoReader;
      this.serial++;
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
      this.drafts ||= new Map();
      if (id !== this.sid) {
        if (this.draft) this.drafts.set(this.sid, this.draft);
        else this.drafts.delete(this.sid);
      }
      const draft = id === this.sid ? this.draft : this.drafts.get(id);
      this.picker = "";
      this.serial++;
      this.sid = id;
      this.rid = "";
      this.runs = [];
      this.page = "工作台";
      this.opened = null;
      this.modal = "";
      this.nav = false;
      this.resetRound();
      this.draft = draft || "";
      if (id) await this.loadRuns(true);
      if (this.sid !== id) return;
      if (latestReport) {
        this.rid =
          [...this.runs].reverse().find((r) => r.result)?.id || this.rid;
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
      this.clearChoice();
      this.readerOn = this.autoReader;
      this.quick = false;
      this.sharePdf = false;
      this.shareData = false;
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
      if (all.some((f) => !f.size || !/\.(csv|pdf|xlsx|xls|tsv|ppt|pptx|docx)$/i.test(f.name)))
        return this.hint("请添加非空的 PDF、Excel、CSV、TSV、PPT、PPTX 或 DOCX 文件");
      if (!this.files.length) this.quick = false;
      this.inheritChoice();
      this.files = all;
      this.uploadKey = "";
    },
    async send() {
      if (this.busy || !this.canSend) return;
      if (this.resumeCommand) return this.action("resume");
      this.picker = "";
      if (!this.files.length && this.run?.state === "planned")
        return this.action("revise", { goal: this.draft });
      await this.lock(async () => {
        if (!this.sid) {
          const s = await this.api("sessions", {});
          this.drafts?.delete("");
          this.sid = s.id;
        }
        const openDialog = !this.files.length && !this.report;
        if (this.files.length) {
          const fd = new FormData();
          this.files.forEach((f) => fd.append("files", f));
          fd.append("goal", this.draft);
          fd.append("mode", this.fullMode ? "full" : "quick");
          fd.append("revision", this.ws.rev);
          if (this.apiPick) fd.append("model_id", this.apiPick);
          this.skillPicks.forEach((id) => fd.append("skill_ids", id));
          this.uploadKey ||= Array.from(
            crypto.getRandomValues(new Uint32Array(4)),
          ).join("-");
          const r = await this.api(
            "sessions/" + this.sid + "/batches",
            fd,
            "POST",
            {
              "Idempotency-Key": this.uploadKey,
            },
          );
          this.rid = r.id;
          this.resetRound();
        } else {
          const target = this.report
            ? "runs/" + this.rid + "/questions"
            : "sessions/" + this.sid + "/messages";
          await this.api(target, {
            question: this.draft,
            ...(!this.report || this.custom
              ? {
                  model_id: this.apiPick,
                  skill_ids: this.skillPicks,
                  revision: this.ws.rev,
                }
              : {}),
          });
          this.draft = "";
        }
        await this.loadRuns();
        if (openDialog) {
          this.show = false;
          this.rid = this.runs.find((r) => r.kind === "dialog")?.id || "";
        }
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
      const ver = ++this.shareSerial;
      if (!id) {
        this.sharePdf = this.pdfs.length > 0;
        this.shareData = false;
      }
      this.recipient = id || this.ws.recipients[0].id;
      this.snap = null;
      const body = {
          job_id: this.rid,
          recipient: this.recipient,
          pdf: this.sharePdf,
          data: this.shareData,
        },
        snap = await this.api("submissions/preview", body);
      if (
        ver === this.shareSerial &&
        this.rid === body.job_id &&
        this.recipient === body.recipient
      ) {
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
          pdf: this.sharePdf,
          data: this.shareData,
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
    writeReport(r) {
      const lines = [
        "# 论文审查记录",
        "",
        r.scope +
          " · " +
          (r.review_mode || "历史报告") +
          " · " +
          (r.returned || r.model || "离线"),
        "",
      ];
      if (r.autonomous) lines.push(r.formal);
      else if (r.formal) lines.push("## " + (r.validated ? "正式报告" : "报告草稿"), "", r.formal, "", "## 脚本初筛线索", "");
      for (const f of r.findings)
        lines.push(
          "## " + f.id + " " + f.title,
          "",
          f.where,
          "",
          f.observation,
          "",
          f.followup,
          "",
        );
      lines.push(
        "## 范围与限制",
        "",
        ...r.warnings,
        "",
        r.formal ? "## 汇总过程记录（请以正式报告为准）" : "## 模型复核建议",
        "",
        r.interpretation || "无模型解读",
      );
      if (r.coverage) {
        const c = r.coverage;
        lines.push(
          "",
          "## 覆盖范围",
          "空白 " + (c.blank||0) + " · 待复核 " + (c.pending??(c.total-c.read)),
          c.read +
            "/" +
            c.total +
            " 页或数据块 · " +
            c.verified +
            "/" +
            c.chars +
            " 字符",
          ...c.groups.map((g) => g.kind + " " + g.done + "/" + g.total),
        );
        lines.push(
          "",
          "## 逐项记录",
          "早期的逐项记录含待验证推测。如有出入，请优先查看原页回查和综合结论。",
        );
        for (const x of c.items)
          lines.push(
            "",
            "### " +
              x.kind +
              " · " +
              x.title +
              " · " +
              x.file +
              " 页/块 " +
              x.pages.join(", "),
            "",
            x.answer,
          );
      }
      if (r.rules?.length) {
        lines.push("", "## 规则核验依据");
        for (const x of r.rules) {
          lines.push("", "### "+x.id+" · "+x.title+" · "+x.state, "", x.scope||"", x.reason, x.link||"", x.gap||"");
          for (const a of x.actions||[]) lines.push("", a.key+" · "+a.file+" · "+a.pages.join(",")+" · "+a.action+" → "+a.result, "> "+a.quote);
        }
      }
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        new Blob([this.fileText(lines.join("\n"),true)], { type: "text/markdown;charset=utf-8" }),
      );
      link.download = this.reportFilename("md");
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 3000);
    },
    download(r) {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(
        new Blob([JSON.stringify({...r, original_files:(this.opened?.files||this.run?.files||[]).map(({alias,name})=>({alias,name}))}, null, 2)], { type: "application/json" }),
      );
      a.download = this.reportFilename("json");
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    },
    async openSub(s, reload = false) {
      const ticket = ++this.serial;
      const row = await this.api("submissions/" + s.id + "/open", {});
      if (ticket !== this.serial) return;
      if (this.page !== "复核收件箱" || (reload && this.opened?.id !== s.id))
        return;
      s.opened = true;
      // A submission grants access to selected documents, not the submitter’s private filenames.
      const files = row.files.map((f, i) => ({...f, name: f.name || ((f.alias.endsWith(".pdf") ? "论文" : "附件") + " " + (i+1) + "." + f.alias.split(".").at(-1))}));
      this.opened = { ...row, files, name: s.name };
      if (!reload) {
        this.readerOn = true;
        this.question = "";
        this.feedback = "";
        document.querySelector(".prefScroll, .page")?.scrollTo(0, 0);
      }
    },
    async review(state) {
      await this.lock(async () => {
        const s = this.opened;
        await this.api("submissions/" + s.id + "/reviews", {
          state,
          feedback: this.feedback,
        });
        await this.openSub(s);
        await this.refresh();
        this.hint("已发送复核意见");
      });
    },
    async ask() {
      await this.lock(async () => {
        const s = this.opened;
        await this.api("submissions/" + s.id + "/questions", {
          question: this.question,
        });
        this.question = "";
        await this.openSub(s, true);
      });
    },
    async library(reset = false) {
      this.lib = await this.api("library");
      this.exportIds = this.exportSkills.map((p) => p.id);
      if (reset) this.choose(this.lib.history[0]);
    },
    choose(h) {
      this.modelId =
        this.models.find((x) => x.id === h.model_id)?.id || this.models[0]?.id;
      this.skillId =
        this.skills.find((x) => x.id === h.skill_id)?.id || this.skills[0]?.id;
      this.testNote = "";
      document.querySelector(".prefScroll, .page")?.scrollTo(0, 0);
    },
    pair() {
      return {
        model_id: this.modelId,
        skill_id: this.skillId,
        version: this.lib.version,
      };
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
                ? r.result.autonomous ? "Runner 已交付 · "+r.result.turns+" 轮模型响应 · "+r.result.session_tools+" 次工具返回\n"+r.result.interpretation.slice(0,280) : "试跑通过 · 检出均值差异 · " +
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
    syncStages() {
      if (this.maxStages) Object.assign(this.spec, {tool_limit:this.spec.limit, unit_limit:this.spec.limit});
    },
    applyBudget() {
      this.maxStages = true;
      this.autoBudget = true;
      const [context, limit] = this.budget;
      Object.assign(this.spec, {context, limit, tool_limit: limit, unit_limit: limit});
    },
    editProfile(p, copy = false) {
      this.autoBudget = this.isModel && !p;
      this.editingId = p && !copy ? p.id : "";
      this.edit = {
        source: p?.id || "",
        key: "",
        name: p ? p.name + (copy ? " 副本" : "") : "",
        spec: JSON.parse(
          JSON.stringify(
            (p || (this.isModel ? null : this.skills[0]))?.spec ||
              (this.isModel
                ? {
                    protocol: "chat",
                    timeout: 900,
                    auth: "bearer",
                    stream: true,
                    token_field: "max_tokens",
                  }
                : { rng: true, images: true, deep: false }),
          ),
        ),
      };
      if (!p && !this.isModel)
        Object.assign(this.edit.spec, {
          prompt: "",
          scope: "all",
          disabled_tools: [],
          format: "列出证据位置、影响和复核建议。",
        });
      if (!p && this.isModel) {
        Object.assign(this.edit.spec, {
          model: "",
          url: "",
          protocol: "chat",
          no_thinking: false,
        });
        this.applyBudget();
      }
      if (this.isModel) {
        const m=this.edit.spec;
        m.timeout ??= 900;
        m.parallel ??= 4;
        m.chunk_bytes ??= 21000;
        m.unit_limit ??= m.limit;
        m.tool_limit ??= m.limit;
        this.maxStages = m.unit_limit >= m.limit && m.tool_limit >= m.limit;
        this.syncStages();
        m.temperature ??= null;
      }
      else {
        this.edit.spec.rounds ??= 3;
        this.edit.spec.disabled_tools ??= [];
      }
      this.createAndUse = false;
      this.modal = this.isModel ? "模型配置" : "Skill 配置";
    },
    executorName(id) {
      return ({messages:"Claude Code",claude:"Claude Code",chat:"Codex",responses:"Codex",codex:"Codex",offline:"离线复算"})[id] || "未知";
    },
    protocol() {
      this.spec.auth = this.spec.protocol === "messages" ? "api_key" : "bearer";
      this.spec.no_thinking = false;
      this.spec.token_field = "max_tokens";
      if (this.autoBudget) this.applyBudget();
      if (this.isModel) this.syncStages();
    },
    async saveProfile() {
      if(this.isModel){
        if(this.spec.temperature==="") this.spec.temperature=null;
        if(this.spec.limit>=this.spec.context) return this.hint("输出上限必须小于上下文，请为输入留出空间");
      }
      if (this.editingDefault) {
        if (this.isModel) this.skillId = this.ws.skill_ids[0];
        else this.modelId = this.ws.model_id;
      }
      await this.lock(async () => {
        const replace = this.editingId && !this.editingDefault;
        const r = await this.api(
          replace ? "library/" + this.editingId : "library",
          this.edit,
          replace ? "PUT" : "POST",
        );
        this.edit = {};
        this.modal = "";
        await this.library();
        if (this.isModel) this.modelId = r.id;
        else this.skillId = r.id;
        this.testNote = "";
        document.querySelector(".prefScroll, .page")?.scrollTo(0, 0);
        await this.refresh();
        this.hint("已保存，可在对话框选择");
      });
      if (this.createAndUse) {await this.applySelection(); if(this.activePair) this.clearChoice();}
    },
    async member(m, role, disabled) {
      try {
        if (confirm("确认更改 " + m.name + " 的权限？该账号需重新登录。"))
          await this.api(
            "members/" + m.id,
            { role, disabled: !!disabled },
            "PATCH",
          );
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
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".composer")) this.picker = "";
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (this.modal) this.modal = "";
        else if (this.prefs) this.prefs = "";
        else {
          this.picker = "";
          this.nav = false;
        }
      }
      if (this.prefs && (e.ctrlKey || e.metaKey) && e.key === "f") {
        e.preventDefault();
        this.$refs.prefSearch?.focus();
      }
    });
    if (this.resetToken) {
      history.replaceState(null, "", location.pathname);
      return;
    }
    this.init().catch((e) => {
      if (e.message !== "请登录") this.hint(e.message);
    });
  },
});
registerReader(app);
app.component("ic", {
  props: ["n"],
  computed: {
    svg() {
      return icons[this.n] || "";
    },
  },
  template: '<span aria-hidden="true" class="iconbox" v-html="svg"></span>',
});
app.component("review-text", {
  props: ["text", "report"],
  render() { return Reports.render(this); },
});
app.component("audit-report", {
  props: ["r"],
  template: "#report",
  data: () => ({ruleFilter:"", ruleQuery:""}),
  watch: {r(){ this.ruleFilter=""; this.ruleQuery=""; }},
  computed: {
    filteredRules(){
      const term = this.ruleQuery.trim().toLowerCase();
      return (this.r.rules||[]).filter(x =>
        (!this.ruleFilter || this.ruleFilter===x.state) &&
        (!term || [x.id,x.title,x.scope,x.reason,x.gap].join(" ").toLowerCase().includes(term)));
    },
  },
});
app.config.errorHandler = (err, vm) => {
  vm?.$root?.hint?.(err.message || "操作失败");
  console.error(err.message);
};
app.mount("#root");
