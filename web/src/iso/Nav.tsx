// One row of links shared by the Digital Twin screens (home, one machine, WhatsApp): the same words in the
// same order on every screen, so whoever is watching always knows where they are and how to get back.
import "./nav.css";

export type Where = "twin" | "machine" | "phones" | "cc" | "floor";

export function TwinNav({
  here,
  machine,
  className = "",
}: {
  here: Where;
  /** the machine the "Machine twin" link opens; without one the link is left out */
  machine?: { id: string; name: string } | null;
  className?: string;
}) {
  const links: { key: Where; label: string; href: string; title: string }[] = [
    { key: "twin", label: "Digital Twin", href: "/", title: "the factory, live" },
    ...(machine
      ? [
          {
            key: "machine" as const,
            label: `${machine.name} ↗`,
            href: `/?view=machine&m=${machine.id}`,
            title: "one machine, close up",
          },
        ]
      : []),
    {
      key: "phones",
      label: "WhatsApp",
      href: "/?view=phones",
      title: "the owner's and the mechanic's phones",
    },
    {
      key: "cc",
      label: "Command centre",
      href: "/?view=cc",
      title: "the operator's desk: agents, cases, costs",
    },
    { key: "floor", label: "Floor", href: "/?view=floor", title: "the classic factory floor" },
  ];
  return (
    <nav className={`twin-nav ${className}`} aria-label="screens">
      {links.map((l) => (
        <a key={l.key} href={l.href} title={l.title} className={l.key === here ? "here" : ""}>
          {l.label}
        </a>
      ))}
    </nav>
  );
}
