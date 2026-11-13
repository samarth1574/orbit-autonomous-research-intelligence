import { cva } from "class-variance-authority";

export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-[color,background-color,border-color,box-shadow] duration-150 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        primary: "bg-primary text-primary-foreground shadow-sm hover:bg-primary/90",
        secondary: "border border-border bg-surface text-foreground shadow-card hover:bg-surface-2",
        outline: "border border-border-strong bg-transparent text-foreground hover:bg-surface-2",
        ghost: "text-muted-foreground hover:bg-surface-2 hover:text-foreground",
        danger: "bg-danger text-danger-foreground shadow-sm hover:bg-danger/90",
        "danger-outline": "border border-danger/40 text-danger-ink hover:bg-danger/10",
        link: "h-auto px-0 text-primary-ink underline-offset-4 hover:underline",
      },
      size: {
        sm: "h-8 px-3 text-[13px]",
        md: "h-9 px-4",
        lg: "h-11 px-5 text-[15px]",
        icon: "size-9",
        "icon-sm": "size-8",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export const badgeVariants = cva(
  "inline-flex max-w-full items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium leading-4 [&_svg]:size-3 [&_svg]:shrink-0",
  {
    variants: {
      tone: {
        neutral: "border-border bg-surface-2 text-muted-foreground",
        primary: "border-primary/25 bg-primary/10 text-primary-ink",
        accent: "border-accent/30 bg-accent/12 text-accent-ink",
        success: "border-success/30 bg-success/12 text-success-ink",
        warning: "border-warning/40 bg-warning/15 text-warning-ink",
        danger: "border-danger/30 bg-danger/10 text-danger-ink",
        info: "border-info/30 bg-info/10 text-info-ink",
        outline: "border-border-strong bg-transparent text-foreground",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export const toneText = {
  neutral: "text-muted-foreground",
  primary: "text-primary-ink",
  accent: "text-accent-ink",
  success: "text-success-ink",
  warning: "text-warning-ink",
  danger: "text-danger-ink",
  info: "text-info-ink",
} as const;

export const toneFill = {
  neutral: "bg-subtle-foreground",
  primary: "bg-primary",
  accent: "bg-accent",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  info: "bg-info",
} as const;

export const toneSvgFill = {
  neutral: "fill-subtle-foreground",
  primary: "fill-primary",
  accent: "fill-accent",
  success: "fill-success",
  warning: "fill-warning",
  danger: "fill-danger",
  info: "fill-info",
} as const;

export const toneStroke = {
  neutral: "stroke-subtle-foreground",
  primary: "stroke-primary",
  accent: "stroke-accent",
  success: "stroke-success",
  warning: "stroke-warning",
  danger: "stroke-danger",
  info: "stroke-info",
} as const;

/** Meter tracks: a lighter step of the fill's own hue. */
export const toneTrack = {
  neutral: "bg-subtle-foreground/15",
  primary: "bg-primary/15",
  accent: "bg-accent/15",
  success: "bg-success/15",
  warning: "bg-warning/20",
  danger: "bg-danger/15",
  info: "bg-info/15",
} as const;
