"use strict";
function registerReader(app) {
  app.component("paper-view", {
    props: ["job", "submission", "files", "guides"],
    emits: ["quote"],
    data: () => ({
      engine: null,
      loading: true,
      error: "",
      alias: "",
      selection: null,
      notes: [],
      visibleNotes: true,
      page: 1,
      count: 0,
      zoom: "fit",
      search: "",
      needle: "",
      matches: [],
      cursor: -1,
      panel: "",
      comment: "",
      crops: [],
      mode: 0,
      blend: 50,
      searching: false,
      metrics: null,
    }),
    watch: {
      markers() { this.paint(); },
    },
    computed: {
      autoNotes() {
        return this.guides.filter(n => n.file === this.alias && n.page <= this.count)
          .sort((a,b) => a.page - b.page);
      },
      markers() {
        return JSON.stringify([this.visibleNotes, this.autoNotes.map(n => [n.id,n.page,n.rects])]);
      },
      path() {
        return "papers/" + this.job + "/" + this.alias;
      },
      suffix() {
        return this.submission ? "?submission=" + this.submission : "";
      },
      source() {
        return "/v1/" + this.path + this.suffix;
      },
      active() {
        return this.files.find((x) => x.alias === this.alias);
      },
    },
    mounted() {
      this.ready = this.open(this.files[0].alias);
    },
    beforeUnmount() {
      this.engine?.destroy();
    },
    methods: {
      async open(alias) {
        this.comment = "";
        this.engine?.destroy();
        this.alias = alias;
        this.page = 1;
        this.count = 0;
        this.notes = [];
        this.selection = null;
        this.panel = "";
        this.loading = true;
        this.error = "";
        this.matches = [];
        this.search = "";
        this.zoom = "fit";
        const engine = (this.engine = Vue.markRaw(
          new PDFReader(this.$refs.root, this.$refs.pages),
        ));
        engine.addEventListener("page", (e) => (this.page = e.detail));
        engine.addEventListener("selection", (e) => {
          if (e.detail) {
            this.selection = e.detail;
            this.panel = "selection";
          }
        });
        engine.addEventListener("guide-annotation", e => {
          const a = this.autoNotes.find(n => n.id === e.detail);
          if (a) this.follow(a);
        });
        engine.addEventListener("annotation", (e) => {
          this.panel = "notes";
          this.selection = null;
        });
        try {
          await engine.load({
            title: this.active?.name || alias,
            pdf_url: this.source,
            file_version: this.active.sha256,
          });
          if (engine !== this.engine) {
            engine.destroy();
            return;
          }
          this.count = engine.pdf.numPages;
          await this.reload();
        } catch (e) {
          this.error = "原文暂时无法打开，请检查文件与授权。";
        } finally {
          if (engine === this.engine) this.loading = false;
        }
      },
      async reload() {
        const engine = this.engine;
        const notes = await this.$root.api(this.path + "/notes" + this.suffix);
        if (engine !== this.engine) return;
        this.notes = notes;
        this.paint();
      },
      paint() {
        if (!this.engine?.pdf || !this.active) return;
        const file_version = this.active.sha256;
        const guides = this.visibleNotes ? this.autoNotes.map(n => ({
          ...n, origin: "ai", guide_item_id: n.id, color: "#f6b535", file_version,
        })) : [];
        this.engine.setAnnotations([...guides, ...this.notes.map(n => ({
          ...n, color: n.mine ? "#e5c43b" : "#79bdb4", file_version,
        }))]);
      },
      async follow(a) {
        await this.$root.focusGuide(a, true);
        await this.locate(a);
      },
      async locate(a) {
        if (!this.files.some((f) => f.alias === a.file))
          return this.$root.hint("未授权该原文");
        if (this.alias !== a.file) this.ready = this.open(a.file);
        await this.ready;
        if (this.alias !== a.file || this.error || a.page < 1 || a.page > this.count)
          return this.$root.hint("该位置无法在原文中定位");
        this.$refs.root.parentElement.scrollIntoView({ block: "nearest" });
        this.panel = "";
        await this.engine.locate({ page: a.page, rects: a.rects || [] });
      },
      async compare(f) {
        this.mode = 0;
        this.crops = [];
        this.metrics = f.metrics;
        const crops = [];
        for (const ref of f.anchors.slice(0, 2)) {
          if (ref.file !== this.alias) await (this.ready = this.open(ref.file));
          const page = await this.engine.pdf.getPage(ref.page);
          const [x, y, w, h] = ref.rects[0],
            v0 = page.getViewport({ scale: 1 }),
            scale = Math.min(3, 1600 / Math.max(w * v0.width, h * v0.height));
          const v = page.getViewport({ scale }),
            c = document.createElement("canvas");
          c.width = Math.max(1, Math.floor(v.width * w));
          c.height = Math.max(1, Math.floor(v.height * h));
          await page.render({
            canvasContext: c.getContext("2d"),
            viewport: v,
            transform: [1, 0, 0, 1, -v.width * x, -v.height * y],
          }).promise;
          crops.push(c.toDataURL());
        }
        this.crops = crops;
        this.panel = "compare";
        this.$el.scrollIntoView({ block: "nearest" });
      },
      async find() {
        if (!this.search.trim() || this.searching) return;
        if (this.search === this.needle && this.matches.length)
          return this.move(1);
        this.needle = this.search;
        this.matches = [];
        this.cursor = -1;
        this.searching = true;
        const engine = this.engine,
          query = this.needle.replace(/\s/g, "").toLowerCase();
        try {
          for (let n = 1; n <= this.count; n++) {
            const page = await engine.pdf.getPage(n),
              data = await page.getTextContent();
            if (engine !== this.engine) return;
            const vp = page.getViewport({ scale: 1 });
            const txt = data.items.filter((i) => i.str);
            if (
              !txt
                .map((i) => i.str)
                .join("")
                .replace(/\s/g, "")
                .toLowerCase()
                .includes(query)
            )
              continue;
            const rects = txt
              .filter((i) =>
                i.str.replace(/\s/g, "").toLowerCase().includes(query),
              )
              .slice(0, 30)
              .map((i) => {
                const [x, y] = vp.convertToViewportPoint(
                  i.transform[4],
                  i.transform[5],
                );
                return [
                  x / vp.width,
                  (y - i.height) / vp.height,
                  i.width / vp.width,
                  i.height / vp.height,
                ];
              });
            this.matches.push({ page: n, rects });
            if (this.cursor < 0) this.move(1);
          }
          if (!this.matches.length) this.$root.hint("未找到可搜索的文字");
        } finally {
          this.searching = false;
        }
      },
      move(delta) {
        const len = this.matches.length;
        if (len) {
          this.cursor = (this.cursor + delta + len) % len;
          this.engine.locate(this.matches[this.cursor]);
        }
      },
      quote() {
        const s = this.selection;
        this.$emit(
          "quote",
          (this.active?.name || this.alias) +
            " 第 " +
            s.page +
            " 页「" +
            s.quote.slice(0, 850) +
            "」请核查这段内容。",
        );
        this.panel = "";
        this.selection = null;
      },
      async save() {
        const s = this.selection;
        await this.$root.api(this.path + "/notes" + this.suffix, {
          page: s?.page || this.page,
          rects: s?.rects || [],
          content: this.comment,
        });
        this.comment = "";
        this.selection = null;
        this.panel = "notes";
        await this.reload();
      },
      async erase(n) {
        await this.$root.api("notes/" + n.id, null, "DELETE");
        await this.reload();
      },
    },
    template: "#reader-template",
  });
  app.component("call-log", { props: ["rows"], template: "#log-template" });
}
