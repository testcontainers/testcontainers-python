from testcontainers.community.dind import DinDContainer


def basic_example():
    with DinDContainer() as dind:
        exit_code, output = dind.exec(["docker", "run", "hello-world"])
        print(f"Exit code: {exit_code}")
        print(f"Output:\n{output.decode('utf-8')}")


if __name__ == "__main__":
    basic_example()
