import paramiko

from testcontainers.community.sftp import SFTPContainer, SFTPUser


def basic_example():
    user = SFTPUser("example", password="test-password")
    with SFTPContainer(users=[user]) as server, paramiko.SSHClient() as ssh:
        # Trust the disposable test container's host key for this connection.
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(
            server.get_container_host_ip(),
            port=server.get_exposed_sftp_port(),
            username=user.name,
            password=user.password,
            allow_agent=False,
            look_for_keys=False,
            timeout=5,
        )
        with ssh.open_sftp() as sftp:
            remote_path = "upload/hello.txt"
            with sftp.open(remote_path, "wb") as remote:
                remote.write(b"Hello, SFTP!")
            with sftp.open(remote_path, "rb") as remote:
                print(f"Downloaded: {remote.read().decode()}")


if __name__ == "__main__":
    basic_example()
