import { Group, UnstyledButton } from "@mantine/core";
import { useLocation, useNavigate } from "react-router-dom";
import { usePublicListen } from "../audio/publicListen";
import { Icon } from "../icons/Icon";
import { TABBAR } from "../nav";

/**
 * Bottom operator tabs for phone / iPad PWA (#486).
 * Shared by the dashboard shell and the standalone `/listen` page so
 * Listen stays reachable without Safari chrome.
 */
export function PhoneTabBar({
  onMore,
  moreOpen = false,
}: {
  onMore?: () => void;
  moreOpen?: boolean;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const { listening: publicListening } = usePublicListen();
  const view = location.pathname.replace(/^\//, "") || "dashboard";

  return (
    <Group h="100%" grow gap={0} className="mor-phone-tabbar">
      {TABBAR.map((item) => {
        const listenLive = item.id === "listen" && publicListening;
        const active = view === item.id;
        return (
          <UnstyledButton
            key={item.id}
            className="mor-tabbar-btn"
            aria-label={listenLive ? `${item.label} (listening)` : item.label}
            aria-current={active ? "page" : undefined}
            onClick={() => {
              // /listen is a top-level route outside the authed shell.
              navigate(item.id === "listen" ? "/listen" : `/${item.id}`);
            }}
            style={{
              height: "100%",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              color:
                active || listenLive ? "var(--mor-brand-blue)" : "var(--mantine-color-dimmed)",
              fontSize: "0.72rem",
              fontWeight: 600,
            }}
          >
            <Icon name={item.icon} size={24} />
            {listenLive ? "Live" : item.label}
          </UnstyledButton>
        );
      })}
      {onMore ? (
        <UnstyledButton
          className="mor-tabbar-btn"
          aria-label="More"
          aria-expanded={moreOpen}
          onClick={onMore}
          style={{
            height: "100%",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            color: moreOpen ? "var(--mor-brand-blue)" : "var(--mantine-color-dimmed)",
            fontSize: "0.72rem",
            fontWeight: 600,
          }}
        >
          <Icon name="more" size={24} />
          More
        </UnstyledButton>
      ) : null}
    </Group>
  );
}
