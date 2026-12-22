"""All TLDs agent implementation"""

import enum
import logging
import uuid
from collections.abc import Iterator
from concurrent import futures

import tld
from dns import exception as dns_exception
from dns import resolver as dns_resolver
from ostorlab.agent import agent
from ostorlab.agent import definitions as agent_definitions
from ostorlab.agent.message import message as m
from ostorlab.agent.mixins import agent_persist_mixin
from ostorlab.runtimes import definitions as runtime_definitions
from rich import logging as rich_logging

logging.basicConfig(
    format="%(message)s",
    datefmt="[%X]",
    level="INFO",
    force=True,
    handlers=[rich_logging.RichHandler(rich_tracebacks=True)],
)
logger = logging.getLogger(__name__)

STORAGE_NAME = "agent_all_tlds_storage"
MAX_CONCURRENT_DNS_QUERIES = 20
DNS_QUERY_TIMEOUT_SECONDS = 5.0


class AllTldsAgent(agent.Agent, agent_persist_mixin.AgentPersistMixin):
    """All TLDs agent."""

    def __init__(
        self,
        agent_definition: agent_definitions.AgentDefinition,
        agent_settings: runtime_definitions.AgentSettings,
    ) -> None:
        agent.Agent.__init__(self, agent_definition, agent_settings)
        agent_persist_mixin.AgentPersistMixin.__init__(self, agent_settings)
        self._dns_resolvers: list[str] = self.args.get("dns_resolvers", [])

    def process(self, message: m.Message) -> None:
        """Generates all possible TLD iteration of a source domain.

        Args:
            message: Domain to process.

        Returns:
            None
        """
        name = message.data.get("name")
        if name is None:
            return

        logger.info("processing name %s", name)
        domain_tld = tld.get_tld(
            name, fix_protocol=True, as_object=True, fail_silently=True
        )
        if not isinstance(domain_tld, tld.Result):
            logger.warning("Failed to get TLD for: %s", name)
            return
        if self.set_add(STORAGE_NAME, domain_tld.domain) is False:
            return
        logger.info("generating tlds for %s", name)
        tlds = tld.get_tld_names()
        domain_names = [f"{domain_tld.domain}{t}" for t in _generate_tlds(tlds=tlds)]
        checker = RegistrationChecker(nameservers=self._dns_resolvers)
        with futures.ThreadPoolExecutor(
            max_workers=MAX_CONCURRENT_DNS_QUERIES
        ) as executor:
            checks = {
                domain_name: executor.submit(checker.is_registered, domain_name)
                for domain_name in domain_names
            }
        registrations = {
            domain_name: check.result() for domain_name, check in checks.items()
        }
        registered_names = [
            domain_name
            for domain_name, is_registered in registrations.items()
            if is_registered is True
        ]
        logger.info(
            "%d of %d tld variants of %s are registered",
            len(registered_names),
            len(domain_names),
            name,
        )
        for domain_name in registered_names:
            self.emit("v3.asset.domain_name", {"name": domain_name})


@enum.unique
class _NsState(enum.Enum):
    """Outcome of an NS query: MISSING is NXDOMAIN, NO_NS an answer without NS records,
    HAS_NS a delegated name, UNKNOWN a failed query."""

    MISSING = enum.auto()
    NO_NS = enum.auto()
    HAS_NS = enum.auto()
    UNKNOWN = enum.auto()


class RegistrationChecker:
    """Checks in DNS whether a domain name is registered."""

    def __init__(self, nameservers: list[str]) -> None:
        """Builds a resolver that only asks the given DNS servers.

        Args:
            nameservers: IP addresses of the DNS resolvers to ask.
        """
        self._resolver = dns_resolver.Resolver(configure=False)
        self._resolver.nameservers = nameservers
        self._resolver.lifetime = DNS_QUERY_TIMEOUT_SECONDS

    def is_registered(self, domain_name: str) -> bool:
        """Return False when DNS says the domain does not exist, or cannot tell it from a random name.

        A TLD that answers for a random name makes every variant look registered: there, only a variant
        whose answer differs from the random name's (NS records or not, or other NS targets) is registered.

        Args:
            domain_name: Domain name to check.

        Returns:
            False if the domain is not registered, True otherwise.
        """
        name_state, name_targets = self._ns_answer(domain_name, variant=domain_name)
        if name_state is _NsState.MISSING:
            return False
        if name_state is _NsState.UNKNOWN:
            return True
        suffix = domain_name.split(".", 1)[1]
        random_name_state, random_name_targets = self._ns_answer(
            f"{uuid.uuid4().hex}.{suffix}", variant=domain_name
        )
        if random_name_state in (_NsState.MISSING, _NsState.UNKNOWN):
            return True
        return (name_state, name_targets) != (random_name_state, random_name_targets)

    def _ns_answer(self, qname: str, variant: str) -> tuple[_NsState, frozenset[str]]:
        try:
            answer = self._resolver.resolve(qname=qname, rdtype="NS")
        except dns_resolver.NXDOMAIN:
            return _NsState.MISSING, frozenset()
        except dns_resolver.NoAnswer:
            return _NsState.NO_NS, frozenset()
        except dns_exception.DNSException as e:
            logger.warning(
                "NS query for %s failed, keeping %s: %s",
                qname,
                variant,
                e,
            )
            return _NsState.UNKNOWN, frozenset()
        return _NsState.HAS_NS, frozenset(str(rdata.target).lower() for rdata in answer)


def _generate_tlds(tlds) -> Iterator[str]:
    """Generates all TLDs iterations."""
    for root in tlds.values():
        node = root.root
        yield from _get_child_tlds("", node)


def _get_child_tlds(partial_tld, node) -> Iterator[str]:
    """Recursive implementation to compose TLDs with their children."""
    for c_tld, c_node in node.children.items():
        if c_tld == "*":
            # * TLD expect an extra string representing the TLD. This will not brute force them, so we ignore them.
            pass
        elif (
            c_node.children is not None
            and "*" in c_node.children
            or c_node.private is True
        ):
            pass
        else:
            new_tld = f".{c_tld}{partial_tld}"
            if c_node.leaf is True:
                yield new_tld
            else:
                yield from _get_child_tlds(new_tld, c_node)


if __name__ == "__main__":
    logger.info("starting agent ...")
    AllTldsAgent.main()
