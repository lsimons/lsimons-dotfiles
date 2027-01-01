import { Plugin } from "@opencode/plugin/tui";
import { createMemo, Show } from "solid-js";
import { contextUsage, formatUsage, footerMetrics } from "./usage.mjs";

export default Plugin.define({
  id: "lsimons.context-bar",
  setup(context) {
    const bar = context.ui.slot({
      append: "prompt.footer.status",
      render(props) {
        const display = createMemo(() => {
          const session = props.sessionID ? context.data.session.get(props.sessionID) : undefined;
          return formatUsage(session ? contextUsage(
            context.data.session.message.list(session.id),
            context.data.location.model.list(session.location),
            session.revert?.messageID,
          ) : undefined);
        });
        const color = () => display().color === "muted"
          ? context.theme.text.muted
          : context.theme.text.feedback[display().color].base;
        return (
          <Show when={props.sessionID && props.mode === "normal" && props.showDetails && context.renderer.width >= 100}>
            <text fg={color()} wrapMode="none" flexShrink={0}>{display().label}</text>
          </Show>
        );
      },
    });
    // Replace the built-in metric contribution via its documented disable ID,
    // not by mutating host renderables. The host still owns the path/spinner.
    const metrics = context.ui.slot({
      append: "prompt.footer",
      render(props) {
        const details = createMemo(() => {
          const session = props.sessionID ? context.data.session.get(props.sessionID) : undefined;
          if (!session) return { activity: "", metrics: [] };
          const jobs = context.data.job.list(session.id);
          const running = context.data.session.family(session.id).filter(
            (id) => id !== session.id && context.data.session.status(id) === "running",
          ).length;
          const activity = [];
          if (running) activity.push(`${running} subagent${running === 1 ? "" : "s"}`);
          for (const [kind, label] of [["codemode", "script"], ["image", "image"], ["video", "video"]]) {
            const count = jobs.filter((job) => job.sessionID === session.id && job.kind === kind).length;
            if (count) activity.push(`${count} ${label}${count === 1 ? "" : "s"}`);
          }
          const shells = context.data.shell.list(session.location).filter((shell) => shell.metadata.sessionID === session.id).length;
          if (shells) activity.push(`${shells} shell${shells === 1 ? "" : "s"}`);
          const usage = contextUsage(context.data.session.message.list(session.id),
            context.data.location.model.list(session.location), session.revert?.messageID);
          return {
            activity: activity.join(" · "),
            metrics: footerMetrics(usage, context.data.session.cost(session.id)),
          };
        });
        const items = () => {
          if (props.mode === "shell") return "esc exit shell mode";
          const info = props.showDetails ? details().metrics : [];
          // Shed extras on narrow terminals, keeping total cost first.
          const visible = context.renderer.width < 100 ? info.slice(0, 1) : info;
          return [details().activity, ...visible].filter(Boolean).join(" · ");
        };
        return <text fg={context.theme.text.muted} wrapMode="none" flexShrink={0}
          onMouseUp={() => details().activity && context.keymap.dispatch("session.child.first")}>
          {items()}
        </text>;
      },
    });
    return () => { metrics(); bar(); };
  },
});
