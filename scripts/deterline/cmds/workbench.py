"""作者工作台命令薄封装（D02）——转发到 deterline.workbench.server。"""

from ..workbench import server


def cmd_workbench(project_path=None, port=None):
    return server.cmd_workbench(project_path, port=port)
