"""Docker port representation differences must not weaken loopback isolation."""

import copy
import unittest

from scripts.cluster import verify_port_bindings


class PortIsolationTests(unittest.TestCase):
    def fixture(self):
        ports = {"6443/tcp": [{"HostIp": "127.0.0.1", "HostPort": "16912"}]}
        return {
            "HostConfig": {"PortBindings": copy.deepcopy(ports), "PublishAllPorts": False},
            "State": {"Running": True},
            "NetworkSettings": {"Ports": copy.deepcopy(ports)},
        }

    def test_explicit_loopback_only(self):
        node = self.fixture()
        self.assertEqual(verify_port_bindings(node), node["HostConfig"]["PortBindings"])

    def test_unbound_image_ports_are_not_host_listeners(self):
        node = self.fixture()
        for view in (node["HostConfig"]["PortBindings"], node["NetworkSettings"]["Ports"]):
            view.update({"80/tcp": None, "443/tcp": [], "8472/udp": None})
        self.assertEqual(set(verify_port_bindings(node)), {"6443/tcp"})

    def test_observed_linux_bare_tcp_port_alias(self):
        node = self.fixture()
        ports = node["HostConfig"]["PortBindings"]
        ports["6443"] = ports.pop("6443/tcp")
        self.assertEqual(verify_port_bindings(node), self.fixture()["HostConfig"]["PortBindings"])
        active = node["NetworkSettings"]["Ports"]
        active["6443"] = active.pop("6443/tcp")
        self.assertEqual(set(verify_port_bindings(node)), {"6443/tcp"})

    def test_alias_collision_and_udp_are_rejected(self):
        for section, key in (("HostConfig", "PortBindings"), ("NetworkSettings", "Ports")):
            for alias_value in (None, [], [{"HostIp": "127.0.0.1", "HostPort": "16912"}]):
                node = self.fixture()
                node[section][key]["6443"] = alias_value
                with self.assertRaises(ValueError):
                    verify_port_bindings(node)
            node = self.fixture()
            ports = node[section][key]
            ports["6443/udp"] = ports.pop("6443/tcp")
            with self.assertRaises(ValueError):
                verify_port_bindings(node)

    def test_public_ipv4_ipv6_or_missing_api_rejected(self):
        for address in ("0.0.0.0", "::", "", "127.0.0.2"):
            with self.subTest(address=address):
                node = self.fixture()
                node["HostConfig"]["PortBindings"]["6443/tcp"][0]["HostIp"] = address
                with self.assertRaises(ValueError):
                    verify_port_bindings(node)
        for missing in (None, []):
            node = self.fixture()
            node["HostConfig"]["PortBindings"]["6443/tcp"] = missing
            with self.assertRaises(ValueError):
                verify_port_bindings(node)

    def test_additional_socket_or_wrong_port_rejected(self):
        for mutate in (
            lambda p: p.update({"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8090"}]}),
            lambda p: p["6443/tcp"].append({"HostIp": "::", "HostPort": "16912"}),
            lambda p: p["6443/tcp"][0].update(HostPort="16913"),
        ):
            node = self.fixture()
            mutate(node["HostConfig"]["PortBindings"])
            with self.assertRaises(ValueError):
                verify_port_bindings(node)

    def test_runtime_bindings_also_checked(self):
        node = self.fixture()
        node["NetworkSettings"]["Ports"]["6443/tcp"][0]["HostIp"] = "0.0.0.0"
        with self.assertRaises(ValueError):
            verify_port_bindings(node)

    def test_publish_all_and_invalid_shapes_rejected(self):
        node = self.fixture()
        node["HostConfig"]["PublishAllPorts"] = True
        with self.assertRaises(ValueError):
            verify_port_bindings(node)
        for value in (None, [], "", {"6443/tcp": False}):
            node = self.fixture()
            node["HostConfig"]["PortBindings"] = value
            with self.assertRaises(ValueError):
                verify_port_bindings(node)


if __name__ == "__main__":
    unittest.main()
