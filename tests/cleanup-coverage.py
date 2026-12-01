"""Exercise the coverage report against real fixture directories and controlled read errors."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cleanup import Cleanup
from catalog import Catalog


def run():
    with TemporaryDirectory() as tmp:
        base=Path(tmp).resolve();profile=base/"data";profile.mkdir();local=base/"Local"
        shader=local/"D3DSCache/0123456789abcdef/6F75932F-7DFC-4FB0-B4B8-12DE1AC415DA.dxcache"
        shader.parent.mkdir(parents=True);shader.write_bytes(b"cache"*4096)
        os.utime(shader,(time.time()-5*86400,)*2)
        denied=local/"Temp";denied.mkdir()
        failed=local/"CrashDumps";failed.mkdir()
        empty=base/"Roaming/Cursor";empty.mkdir(parents=True)
        kept=shader.with_name("F4EB2D6C-ED2B-4BDD-AD9D-F913287E6768.dxcache")
        kept.write_bytes(b"keep"*1024)
        engine=Cleanup(profile,local,lambda:{kept:["已固定"]},Catalog(profile))
        original=os.scandir
        def entries(path):
            if path==denied:raise PermissionError(13,"拒绝访问")
            if path==failed:raise OSError(23,"设备读取失败")
            return original(path)
        with patch.object(engine,"running_browsers",return_value=set()),patch("os.scandir",entries):
            rows=engine.scan()
        report=engine.sources().coverage.report(rows,["Cursor","Cursor Tools","未收录的软件"],[("Cursor Tools","")])
        sources={s["owner"]:s for s in report["sources"]}
        assert sources["用户临时文件"]["status"]=="denied"
        assert sources["应用崩溃转储"]["status"]=="failed"
        assert sources["Cursor 网页缓存"]["status"]=="empty"
        assert sources["Firefox 网页缓存"]["status"]=="missing"
        dx=sources["DirectX 着色器缓存"]
        candidate=next(r for r in rows if r["path"]==str(shader))
        assert dx["status"]=="eligible" and dx["eligibleFiles"]==1 and dx["protectedEntries"]==1
        assert dx["eligibleBytes"]==candidate["allocated"] and "id" in candidate
        assert sum(s["eligibleBytes"] for s in sources.values())==candidate["allocated"]
        apps={item["name"]:item for item in report["apps"]}
        assert "Cursor 网页缓存" in apps["Cursor"]["owners"]
        assert not apps["未收录的软件"]["owners"] and not apps["Cursor Tools"]["owners"]
        assert set(apps["Cursor Tools"]["origins"])=={"Windows 安装记录","应用索引"}
        assert any(str(denied)==p["path"] and p["problems"] for p in sources["用户临时文件"]["locations"])
        print("PASS scan coverage for two error classes, empty, absent, exact software matching, protected exclusion and actual eligible bytes")
        web=local/"Packages/OpenAI.Codex_2p2nqsd0c76g0/LocalCache/Roaming/Codex/web/Codex"
        group=web/"Default/Code Cache/js"
        group.mkdir(parents=True)
        (group/"index").write_bytes(bytes.fromhex("305c72a71b6dfbfc")+bytes(32))
        original=group/"0123456789abcdef_0"
        original.write_bytes(b"compiled code"*2048)
        user_file=web/"artifact-sessions/user-project.png"
        user_file.parent.mkdir();user_file.write_bytes(b"keep project")
        def group_result():
            scanned=engine.scan()
            assert all(r["path"]!=str(user_file) for r in scanned)
            return next(r for r in scanned if r["path"]==str(group))
        with patch.object(engine,"running_browsers",return_value={"codex.exe"}):
            row=group_result();assert row["kind"]=="protect" and "id" not in row
        with patch.object(engine,"running_browsers",return_value=set()):
            row=group_result();assert row["kind"]=="cache" and row["members"]==2
            moved=engine.move([row["id"]]);assert moved[0]["ok"] and not group.exists()
            restored=engine.finish([engine.held()[0]["id"]],"restore");assert restored[0]["ok"]
            assert original.read_bytes()==b"compiled code"*2048 and user_file.read_bytes()==b"keep project"
            (group/"project-note.txt").write_text("keep","utf8")
            row=group_result();assert row["kind"]=="protect" and "id" not in row
        print("PASS Codex compiler cache protects running owner, artifacts and unknown members; closed fixture quarantines and restores")
        aumid="OpenAI.Codex_2p2nqsd0c76g0!App"
        start_apps=[{"Name":"ChatGPT","AppID":aumid},{"Name":"Codex","AppID":"Unknown.Codex_0123456789abc!App"}]
        index=[("ChatGPT",r"C:\Tools\DragonCodexBoot.exe"),("ChatGPT","shell:AppsFolder\\"+aumid)]
        entries=engine.sources().coverage.report([],[],index,start_apps)["apps"]
        official=next(a for a in entries if a["package"]==aumid)
        assert len(entries)==3 and set(official["owners"])=={"Codex 脚本编译缓存","Codex 图形编译缓存"}
        assert set(official["origins"])=={"Windows 开始菜单","应用索引"}
        assert all(not a["owners"] for a in entries if a!=official)
        print("PASS Windows package identity works across display names and separates same-name shortcuts and different publishers")


if __name__=="__main__":run()
