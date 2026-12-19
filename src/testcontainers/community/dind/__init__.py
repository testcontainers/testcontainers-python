#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy


class DinDContainer(DockerContainer):
    """
    DinD container.

    Example:

        .. doctest::
            >>> from testcontainers.community.dind import DinDContainer

            >>> with DinDContainer() as dind:
            ...    error_code, output = dind.exec(["docker", "run", "hello-world"])
    """

    DOCKER_DAEMON_PORT = 2375

    def __init__(self, image="docker:28.0.1-dind", **kwargs: object) -> None:
        super().__init__(image, **kwargs)
        self.with_exposed_ports(self.DOCKER_DAEMON_PORT)
        self.with_env("DOCKER_HOST", f"tcp://{self.get_container_host_ip()}:{self.DOCKER_DAEMON_PORT}")
        self.with_command("dockerd -H tcp://0.0.0.0:" + str(self.DOCKER_DAEMON_PORT) + " --tls=false")
        self.with_kwargs(privileged=True, cgroupns="host")
        self.with_tmpfs_mount("/run")
        self.with_tmpfs_mount("/var/run")
        self.waiting_for(HttpWaitStrategy(self.DOCKER_DAEMON_PORT, "/_ping"))
