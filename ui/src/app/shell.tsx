import { useQuery } from "@tanstack/react-query"
import { useState, type ReactNode } from "react"
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useParams,
} from "react-router"
import {
  Activity01Icon,
  Add01Icon,
  ArrowDown01Icon,
  CpuIcon,
  Database01Icon,
  DashboardSquare01Icon,
  Folder01Icon,
  Key01Icon,
  Logout01Icon,
  Moon02Icon,
  Notebook01Icon,
  PackageIcon,
  Rocket01Icon,
  Search01Icon,
  Settings01Icon,
  Sun03Icon,
  TestTube01Icon,
  Upload01Icon,
  WorkflowSquare10Icon,
  CubeIcon,
} from "@hugeicons/core-free-icons"

import { CommandMenu } from "@/app/command-menu"
import { Icon, type IconSvgElement } from "@/components/app/icon"
import { Logo, LogoMark } from "@/components/app/logo"
import { useTheme } from "@/components/theme-provider"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Kbd } from "@/components/ui/kbd"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { api } from "@/lib/api"
import { logout, useMe } from "@/lib/auth"
import { initials } from "@/lib/format"
import { qk } from "@/lib/query"
import type { Project } from "@/lib/types"

type NavItem = {
  label: string
  to: string
  icon: IconSvgElement
  end?: boolean
}

function projectNav(slug: string): { label: string; items: NavItem[] }[] {
  const base = `/p/${slug}`
  return [
    {
      label: "",
      items: [
        { label: "Overview", to: base, icon: DashboardSquare01Icon, end: true },
        { label: "Workspace", to: `${base}/workspace`, icon: Folder01Icon },
        { label: "Data", to: `${base}/data`, icon: Database01Icon },
        { label: "Jobs", to: `${base}/jobs`, icon: WorkflowSquare10Icon },
        { label: "Compute", to: `${base}/compute`, icon: CpuIcon },
      ],
    },
    {
      label: "Machine learning",
      items: [
        {
          label: "Experiments",
          to: `${base}/experiments`,
          icon: TestTube01Icon,
        },
        { label: "Models", to: `${base}/models`, icon: CubeIcon },
        { label: "Serving", to: `${base}/serving`, icon: Rocket01Icon },
        { label: "Monitoring", to: `${base}/monitoring`, icon: Activity01Icon },
      ],
    },
    {
      label: "Project",
      items: [
        {
          label: "Environments",
          to: `${base}/environments`,
          icon: PackageIcon,
        },
        { label: "Settings", to: `${base}/settings`, icon: Settings01Icon },
      ],
    },
  ]
}

export function AppShell() {
  const [commandOpen, setCommandOpen] = useState(false)
  return (
    <SidebarProvider className="h-svh">
      <AppSidebar />
      <SidebarInset className="min-w-0 overflow-hidden">
        <TopBar onSearch={() => setCommandOpen(true)} />
        <main className="min-h-0 flex-1 scrollbar-thin overflow-y-auto">
          <Outlet />
        </main>
      </SidebarInset>
      <CommandMenu open={commandOpen} onOpenChange={setCommandOpen} />
    </SidebarProvider>
  )
}

function AppSidebar() {
  const { slug } = useParams()
  const groups = slug ? projectNav(slug) : []
  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="h-12 justify-center border-b border-sidebar-border px-3">
        <Link
          to="/"
          className="flex items-center gap-2 overflow-hidden"
          aria-label="MiniBricks home"
        >
          <span className="group-data-[collapsible=icon]:hidden">
            <Logo />
          </span>
          <span className="hidden group-data-[collapsible=icon]:block">
            <LogoMark />
          </span>
        </Link>
      </SidebarHeader>
      <SidebarContent className="gap-0">
        {slug ? <NewMenu slug={slug} /> : null}
        {groups.map((group) => (
          <SidebarGroup key={group.label || "main"} className="py-1">
            {group.label ? (
              <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
            ) : null}
            <SidebarGroupContent>
              <SidebarMenu>
                {group.items.map((item) => (
                  <NavEntry key={item.to} item={item} />
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}
        {slug ? null : (
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                <NavEntry
                  item={{
                    label: "Projects",
                    to: "/projects",
                    icon: Folder01Icon,
                  }}
                />
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        )}
      </SidebarContent>
      <SidebarFooter className="border-t border-sidebar-border">
        <SidebarMenu>
          <NavEntry
            item={{
              label: "API tokens",
              to: "/settings/tokens",
              icon: Key01Icon,
            }}
          />
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}

function NavEntry({ item }: { item: NavItem }) {
  const location = useLocation()
  const active = item.end
    ? location.pathname === item.to
    : location.pathname.startsWith(item.to)
  return (
    <SidebarMenuItem>
      <SidebarMenuButton asChild isActive={active} tooltip={item.label}>
        <NavLink to={item.to} end={item.end}>
          <Icon icon={item.icon} />
          <span>{item.label}</span>
        </NavLink>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

/** Databricks-style "+ New" entry point at the top of the sidebar. */
function NewMenu({ slug }: { slug: string }) {
  const navigate = useNavigate()
  const base = `/p/${slug}`
  return (
    <SidebarGroup className="pt-3 pb-1">
      <SidebarMenu>
        <SidebarMenuItem>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <SidebarMenuButton
                tooltip="New"
                className="border border-sidebar-border bg-background font-medium shadow-xs hover:bg-background"
              >
                <Icon icon={Add01Icon} />
                <span>New</span>
              </SidebarMenuButton>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" side="right" className="w-52">
              <DropdownMenuGroup>
                <DropdownMenuItem
                  onSelect={() => navigate(`${base}/workspace?new=notebook`)}
                >
                  <Icon icon={Notebook01Icon} />
                  Notebook
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => navigate(`${base}/jobs?new=1`)}
                >
                  <Icon icon={WorkflowSquare10Icon} />
                  Job
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => navigate(`${base}/data?upload=1`)}
                >
                  <Icon icon={Upload01Icon} />
                  Dataset upload
                </DropdownMenuItem>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem
                  onSelect={() => navigate(`${base}/compute?new=server`)}
                >
                  <Icon icon={CpuIcon} />
                  Notebook server
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => navigate(`${base}/serving?new=1`)}
                >
                  <Icon icon={Rocket01Icon} />
                  Serving endpoint
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </SidebarMenuItem>
      </SidebarMenu>
    </SidebarGroup>
  )
}

function TopBar({ onSearch }: { onSearch: () => void }) {
  return (
    <div className="flex h-12 shrink-0 items-center gap-2 border-b bg-surface px-3">
      <SidebarTrigger className="text-muted-foreground" />
      <ProjectSwitcher />
      <div className="flex flex-1 justify-center px-2">
        <button
          type="button"
          onClick={onSearch}
          className="flex h-7 w-full max-w-md items-center gap-2 rounded-md border bg-background px-2.5 text-xs text-muted-foreground transition-colors hover:border-ring/50 hover:text-foreground"
        >
          <Icon icon={Search01Icon} className="size-3.5" />
          <span className="flex-1 text-left">
            Search notebooks, runs, models…
          </span>
          <Kbd>⌘K</Kbd>
        </button>
      </div>
      <UserMenu />
    </div>
  )
}

function ProjectSwitcher() {
  const { slug } = useParams()
  const navigate = useNavigate()
  const projects = useQuery({
    queryKey: qk.projects,
    queryFn: () => api.get<Project[]>("/api/projects"),
  })
  const current = projects.data?.find((p) => p.slug === slug)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" className="max-w-56 gap-1.5 font-medium">
          <span className="truncate">
            {current ? current.name : "Select a project"}
          </span>
          <Icon icon={ArrowDown01Icon} data-icon="inline-end" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>Projects</DropdownMenuLabel>
        <DropdownMenuGroup>
          {(projects.data ?? []).map((project) => (
            <DropdownMenuItem
              key={project.id}
              onSelect={() => navigate(`/p/${project.slug}`)}
            >
              <span className="flex size-5 items-center justify-center rounded bg-accent text-[10px] font-semibold text-accent-foreground uppercase">
                {project.name.slice(0, 1)}
              </span>
              <span className="flex-1 truncate">{project.name}</span>
              {project.slug === slug ? (
                <span className="text-xs text-primary">current</span>
              ) : null}
            </DropdownMenuItem>
          ))}
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => navigate("/projects?new=1")}>
            <Icon icon={Add01Icon} />
            New project
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => navigate("/projects")}>
            <Icon icon={Folder01Icon} />
            All projects
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function UserMenu() {
  const me = useMe()
  const { theme, setTheme } = useTheme()
  const navigate = useNavigate()
  const name = me.data?.display_name || me.data?.username || ""
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="rounded-full"
          aria-label="Account"
        >
          <Avatar className="size-7">
            <AvatarFallback className="bg-accent text-[11px] font-semibold text-accent-foreground uppercase">
              {initials(name)}
            </AvatarFallback>
          </Avatar>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="flex flex-col">
          <span className="text-sm font-medium text-foreground">{name}</span>
          <span className="text-xs font-normal text-muted-foreground">
            {me.data?.is_org_admin ? "Organization admin" : "Member"}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => navigate("/settings/tokens")}>
            <Icon icon={Key01Icon} />
            API tokens
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            <Icon icon={theme === "dark" ? Sun03Icon : Moon02Icon} />
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </DropdownMenuItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => void logout()}>
            <Icon icon={Logout01Icon} />
            Sign out
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Full-height page area for screens that manage their own scrolling (notebook editor). */
export function FullBleed({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-0 flex-col">{children}</div>
}
