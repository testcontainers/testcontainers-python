from testcontainers.community.dind import DinDContainer


def test_docker_run_dind():
    with DinDContainer() as dind:
        error_code, output = dind.exec(["docker", "run", "hello-world"])
        assert error_code == 0, f"Unexpected error code: {error_code}"
        output_text = output.decode("utf-8")
        assert output_text.find("Hello from Docker") > -1, f"Expected Hello from Docker, but got {output_text}"
