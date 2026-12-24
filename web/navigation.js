"use strict";
const sections = {
  general: "通用与外观", chat: "对话", security: "账号与安全",
  models: "模型与 API", skills: "Skill 库", history: "启用记录",
  users: "用户", activity: "操作记录",
};
const views = ["report", "files", "logs"];
const navigation = {
  data: () => ({ navigating: true, routeTicket: 0 }),
  computed: {
    routePath() {
      if (this.prefs) return "/settings/" + Object.keys(sections).find(k => sections[k] === this.prefs);
      if (this.page === "我的会话") return "/sessions";
      if (this.page === "复核收件箱") return "/inbox" + (this.opened ? "/" + this.opened.id : "");
      if (!this.sid) return "/";
      const base = "/sessions/" + this.sid;
      if (!this.rid || this.dialog && this.runs.length === 1) return base;
      const pane = !this.dialog && (this.show || (!this.reading && this.tab)) ? "/" + views[this.tab] : "";
      return base + "/runs/" + this.rid + pane;
    },
  },
  watch: {
    routePath() {
      if (!this.me || this.navigating) return;
      const before = location.pathname;
      const upgrade = before === "/sessions/" + this.sid && this.routePath.startsWith(before + "/runs/");
      this.syncPath(upgrade);
    },
  },
  methods: {
    syncPath(replace = false) {
      const path = this.routePath;
      document.title = [this.prefs || (this.work ? this.session?.name : this.page), "Facutality"].filter(Boolean).join(" · ");
      if (path === location.pathname) return;
      history[replace ? "replaceState" : "pushState"](null, "", path);
    },
    async restorePath() {
      const ticket = ++this.routeTicket;
      this.navigating = true;
      const path = location.pathname.replace(/\/$/, "");
      const session = path.match(/^\/sessions\/([\w-]+)(?:\/runs\/([\w-]+)(?:\/(report|files|logs))?)?$/);
      const settings = path.match(/^\/settings\/([a-z]+)$/);
      const inbox = path.match(/^\/inbox(?:\/([\w-]+))?$/);
      this.modal = this.picker = this.prefQuery = this.prefs = "";
      this.nav = false;
      try {
        if (settings && this.prefLinks.some(x => x[0] === sections[settings[1]])) {
          await this.openPrefs(sections[settings[1]]);
        } else if (inbox && this.admin) {
          if (this.page !== "复核收件箱" || this.opened?.id !== inbox[1]) await this.go("复核收件箱");
          if (ticket !== this.routeTicket) return;
          const record = this.inbox.find(x => x.id === inbox[1]);
          // Do not automatically accept a previously unopened submission from a URL.
          if (record?.opened && this.opened?.id !== record.id) await this.openSub(record);
          else if (inbox[1] && !record?.opened) this.hint("请从收件箱接收可用的提交");
        } else if (path === "/sessions") {
          await this.go("我的会话");
        } else if (session && this.sessions.some(s => s.id === session[1])) {
          if (!this.work || this.sid !== session[1]) await this.enter(session[1]);
          if (ticket !== this.routeTicket) return;
          const run = this.runs.find(r => r.id === session[2]);
          if (session[2] && !run) this.hint("该轮次不可用");
          this.rid = run?.id || this.runs.at(-1)?.id || "";
          this.show = !!session[3] && !this.dialog;
          this.tab = Math.max(0, views.indexOf(session[3]));
        } else {
          if (path) this.hint("页面不存在或无权访问");
          if (!this.work || this.sid) await this.enter();
        }
      } finally {
        await Vue.nextTick();
        if (ticket === this.routeTicket) {
          this.navigating = false;
          this.syncPath(true);
        }
      }
    },
  },
  mounted() {
    window.addEventListener("popstate", () => {
      if (this.me) this.restorePath().catch(e => this.hint(e.message));
    });
  },
};
