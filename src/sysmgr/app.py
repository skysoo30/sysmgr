"""시스템 유지관리 도구 실행 진입점."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sysmgr.ui.main_window import run_gui


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--self-check" in args:
        from sysmgr.services.scan_service import ScanService

        snap = ScanService().run_full_scan()
        payload = {
            "collected_at": snap.collected_at,
            "app_version": snap.app_version,
            "frozen": bool(getattr(sys, "frozen", False)),
            "hostname": snap.system_info.hostname if snap.system_info else None,
            "os_name": snap.system_info.os_name if snap.system_info else None,
            "os_build": snap.system_info.os_build if snap.system_info else None,
            "memory_total_bytes": snap.system_info.memory_total_bytes if snap.system_info else None,
            "disks_count": len(snap.system_info.disks) if snap.system_info else 0,
            "updates_count": len(snap.updates),
            "installed_apps_count": len(snap.installed_apps),
            "dev_env_installed": [
                {
                    "product": d.product_name, "version": d.version, "registered_version": d.registered_version,
                    "path": d.install_path, "service": d.service_status,
                }
                for d in snap.dev_envs
                if d.installed
            ],
            "errors": snap.errors,
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if "--out" in args:
            idx = args.index("--out")
            if idx + 1 < len(args):
                Path(args[idx + 1]).write_text(text, encoding="utf-8")
        elif sys.stdout is not None:
            print(text)
        return 0

    if "--smoke-gui" in args:
        import tkinter as tk
        from sysmgr.core.models import LibraryItem, ProjectInfo, ScanSnapshot
        from sysmgr.services.patch_service import product_rows
        from sysmgr.ui.main_window import MainWindow
        from sysmgr.ui.theme import enable_windows_dpi_awareness

        enable_windows_dpi_awareness()
        root = tk.Tk()
        win = MainWindow(root, auto_scan=False)
        snapshot = ScanSnapshot(projects=[
            ProjectInfo("SmokeProject", "SmokeProject", venv_path="SmokeProject/.venv",
                        libraries=[LibraryItem("Django", "5.1.4")]),
        ])
        try:
            win.patch_view.update_data(snapshot)
            win.nav_buttons["patches"].invoke()
            view = win.patch_view
            view.notebook.select(view.projects)
            root.update()
            detail = view.show_details(product_rows(snapshot)[0])
            root.update()
            if not detail.winfo_ismapped():
                raise tk.TclError("보안 패치 상세 창이 표시되지 않았습니다.")
            detail.destroy()
            view.notebook.select(view.guide)
            root.update()
            if not view.guide.winfo_ismapped():
                raise tk.TclError("보안패치 안내 탭이 표시되지 않았습니다.")
            win._switch_view("system")
        except tk.TclError as error:
            if sys.stderr is not None:
                print(str(error), file=sys.stderr)
            root.destroy()
            return 1
        # 초기 스캔이 시작되고 GUI가 오류 없이 렌더링된 후 정상 종료 검증
        root.after(150, win.start_full_scan)
        root.after(4000, root.destroy)
        root.mainloop()
        return 0 if win is not None else 1

    run_gui(auto_scan=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
