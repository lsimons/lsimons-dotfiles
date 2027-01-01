import { Plugin } from "@opencode/plugin/tui";
import { createMemo, Show } from "solid-js";
import { contextUsage, formatUsage } from "./usage.mjs";

export default Plugin.define({
  id: "lsimons.context-bar",
  setup(context) {
    return context.ui.slot({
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
  },
});
