"""Unittests for the AllTlds Agent."""

import json
import pathlib

import dns.resolver
import dns.rrset
import pytest
from ostorlab.agent import definitions as agent_definitions
from ostorlab.agent.message import message
from ostorlab.runtimes import definitions as runtime_definitions
from ostorlab.utils import definitions as utils_definitions
from pytest_mock import plugin

from agent import all_tlds_agent as all_tlds_agent_module


def _answer_only_variants(result: object):
    """Builds a resolve() stand-in: variants of somedomain get the result, any other name does not exist."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname.startswith("somedomain.") is False:
            raise dns.resolver.NXDOMAIN()
        if isinstance(result, Exception):
            raise result
        return result

    return _resolve


def testAgentAllTldsAgent_whenDomainSeenForFirstTime_emitsAllAllTlds(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """Unittest for emitting all possible TLD for a known domain."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=_answer_only_variants(mocker.MagicMock()),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )
    all_tlds_agent.process(msg)

    assert len(agent_mock) > 100
    assert "somedomain.co" in (a.data.get("name") for a in agent_mock)


def testAgentAllTldsAgent_whenTLDHasStart_isNotIncluded(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """Unittest for emitting all possible TLD for a known domain."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=_answer_only_variants(mocker.MagicMock()),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )
    all_tlds_agent.process(msg)

    assert len(agent_mock) > 100
    assert "somedomain.mm" not in (a.data.get("name") for a in agent_mock)


def testAgentAllTldsAgent_whenDomainSeenForASecondTime_emitsNothing(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """Unittest for ensuring a domain is processed only once."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=_answer_only_variants(mocker.MagicMock()),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )
    all_tlds_agent.process(msg)
    previously_sent = len(agent_mock)
    all_tlds_agent.process(msg)
    assert len(agent_mock) - previously_sent == 0


def testAgentAllTldsAgent_whenAllTheGeneratedMessage_emitsNothingInfinite(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """Unittest for ensuring a domain do not generate non ending TLD combinations."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=_answer_only_variants(mocker.MagicMock()),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )
    all_tlds_agent.process(msg)
    previously_sent = len(agent_mock)
    for emitted_message in agent_mock:
        all_tlds_agent.process(emitted_message)

    assert len(agent_mock) - previously_sent == 0


def testAgentAllTldsAgent_whenDomainHasNoTLD_emitsNothing(
    all_tlds_agent, agent_mock, agent_persist_mock
):
    """Unittest for ensuring a domain is processed only once."""
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "localhost"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) == 0


def testAgentAllTldsAgent_whenVariantsDoNotExist_emitsNothing(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A variant whose NS query returns NXDOMAIN is not registered, so it is not emitted."""
    resolve_mock = mocker.patch(
        "dns.resolver.Resolver.resolve", side_effect=dns.resolver.NXDOMAIN()
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) == 0
    assert resolve_mock.call_count > 100
    assert (
        mocker.call(qname="somedomain.co", rdtype="NS") in resolve_mock.call_args_list
    )


def testAgentAllTldsAgent_whenOnlyOneVariantIsRegistered_emitsOnlyIt(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """Only the variants that DNS knows are emitted."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=[mocker.MagicMock()] + [dns.resolver.NXDOMAIN()] * 5000,
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) == 1


def testAgentAllTldsAgent_whenVariantExistsWithoutNsRecords_emitsIt(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A name that exists without its own NS records (NoAnswer) is not proven unregistered."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        side_effect=_answer_only_variants(dns.resolver.NoAnswer()),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) > 100
    assert "somedomain.co" in (a.data.get("name") for a in agent_mock)


def testAgentAllTldsAgent_whenTldAnswersAnyNameWithoutNsRecords_emitsNothing(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A TLD that answers a random name the same way says nothing about the variant."""
    mocker.patch("dns.resolver.Resolver.resolve", side_effect=dns.resolver.NoAnswer())
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) == 0


def testAgentAllTldsAgent_whenTldAnswersAnyNameWithNsRecords_emitsNothing(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """NS records that a random name also gets do not prove a registration."""
    mocker.patch(
        "dns.resolver.Resolver.resolve",
        return_value=dns.rrset.from_text("any.", 300, "IN", "NS", "ns1.wildcard."),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) == 0


def testAgentAllTldsAgent_whenVariantHasOtherNsThanWildcardDelegation_emitsIt(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A variant delegated to its own nameservers stands out from the wildcard delegation."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname == "somedomain.co":
            return dns.rrset.from_text(qname, 300, "IN", "NS", "ns1.somedomain.net.")
        if qname.endswith(".co"):
            return dns.rrset.from_text(qname, 300, "IN", "NS", "ns1.wildcard.")
        raise dns.resolver.NXDOMAIN()

    mocker.patch("dns.resolver.Resolver.resolve", side_effect=_resolve)
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert [a.data.get("name") for a in agent_mock] == ["somedomain.co"]


def testAgentAllTldsAgent_whenVariantHasNsRecordsOnWildcardTld_emitsIt(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A delegated variant stands out on a TLD whose random names get no NS records."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname == "somedomain.co":
            return mocker.MagicMock()
        if qname.endswith(".co"):
            raise dns.resolver.NoAnswer()
        raise dns.resolver.NXDOMAIN()

    mocker.patch("dns.resolver.Resolver.resolve", side_effect=_resolve)
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert [a.data.get("name") for a in agent_mock] == ["somedomain.co"]


def testAgentAllTldsAgent_whenVariantHasNoNsRecordsOnWildcardDelegatedTld_emitsIt(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A variant without NS records on a TLD that delegates random names exists apart from the wildcard."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname == "somedomain.co":
            raise dns.resolver.NoAnswer()
        if qname.endswith(".co"):
            return mocker.MagicMock()
        raise dns.resolver.NXDOMAIN()

    mocker.patch("dns.resolver.Resolver.resolve", side_effect=_resolve)
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert [a.data.get("name") for a in agent_mock] == ["somedomain.co"]


def testAgentAllTldsAgent_whenWildcardProbeTimesOut_emitsTheVariant(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A probe that fails says nothing about the TLD, so the variant is kept."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname.startswith("somedomain."):
            return mocker.MagicMock()
        raise dns.resolver.LifetimeTimeout()

    mocker.patch("dns.resolver.Resolver.resolve", side_effect=_resolve)
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) > 100
    assert "somedomain.co" in (a.data.get("name") for a in agent_mock)


def testAgentAllTldsAgent_whenRegistrationCheckTimesOut_emitsTheVariant(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """A timed-out check says nothing about the registration, so the variant is kept."""
    mocker.patch(
        "dns.resolver.Resolver.resolve", side_effect=dns.resolver.LifetimeTimeout()
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    assert len(agent_mock) > 100
    assert "somedomain.co" in (a.data.get("name") for a in agent_mock)


def testAgentAllTldsAgent_whenNoDnsResolversArgGiven_queriesDefaultPublicResolvers(
    all_tlds_agent, agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """The check does not depend on the host's resolver, which can be too slow."""
    resolve_mock = mocker.patch.object(
        dns.resolver.Resolver,
        "resolve",
        autospec=True,
        side_effect=dns.resolver.NXDOMAIN(),
    )
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    all_tlds_agent.process(msg)

    resolver = resolve_mock.call_args.args[0]
    assert resolver.nameservers == ["8.8.8.8", "1.1.1.1"]


def testAgentAllTldsAgent_whenDnsResolversArgGiven_queriesThem(
    agent_mock, agent_persist_mock, mocker: plugin.MockerFixture
):
    """The resolvers set in the scan settings replace the default public ones."""
    resolve_mock = mocker.patch.object(
        dns.resolver.Resolver,
        "resolve",
        autospec=True,
        side_effect=dns.resolver.NXDOMAIN(),
    )
    with (pathlib.Path(__file__).parent.parent / "ostorlab.yaml").open() as yaml_o:
        definition = agent_definitions.AgentDefinition.from_yaml(yaml_o)
    settings = runtime_definitions.AgentSettings(
        key="agent/ostorlab/all_tlds",
        bus_url="NA",
        bus_exchange_topic="NA",
        args=[
            utils_definitions.Arg(
                name="dns_resolvers",
                type="array",
                value=json.dumps(["10.0.0.53"]).encode(),
            )
        ],
        healthcheck_port=5301,
        redis_url="redis://guest:guest@localhost:6379",
    )
    agent = all_tlds_agent_module.AllTldsAgent(definition, settings)
    msg = message.Message.from_data(
        selector="v3.asset.domain_name", data={"name": "somedomain.com"}
    )

    agent.process(msg)

    resolver = resolve_mock.call_args.args[0]
    assert resolver.nameservers == ["10.0.0.53"]


def testRegistrationChecker_whenSuffixHasSeveralLabels_probesARandomNameUnderTheFullSuffix(
    mocker: plugin.MockerFixture,
):
    """The wildcard probe asks about a random name under the whole suffix, not its last label."""
    resolve_mock = mocker.patch(
        "dns.resolver.Resolver.resolve", return_value=mocker.MagicMock()
    )
    checker = all_tlds_agent_module.RegistrationChecker(nameservers=["8.8.8.8"])

    checker.is_registered("somedomain.co.uk")

    probe = resolve_mock.call_args_list[1].kwargs
    label, suffix = probe["qname"].split(".", 1)
    assert probe["rdtype"] == "NS"
    assert suffix == "co.uk"
    assert label != "somedomain"


def testRegistrationChecker_whenWildcardProbeFails_logsTheVariantItKeeps(
    mocker: plugin.MockerFixture, caplog: pytest.LogCaptureFixture
):
    """A failed probe is logged against the variant it keeps, not only the random name."""

    def _resolve(qname: str, rdtype: str) -> object:
        if qname == "somedomain.ngo.za":
            return mocker.MagicMock()
        raise dns.resolver.LifetimeTimeout()

    mocker.patch("dns.resolver.Resolver.resolve", side_effect=_resolve)
    checker = all_tlds_agent_module.RegistrationChecker(nameservers=["8.8.8.8"])

    is_registered = checker.is_registered("somedomain.ngo.za")

    assert is_registered is True
    assert "keeping somedomain.ngo.za" in caplog.text
