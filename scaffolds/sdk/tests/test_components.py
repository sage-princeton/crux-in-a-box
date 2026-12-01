import pytest  # noqa: D100  # TODO(AE-397)

from crux_scaffold.components import Component, Options, Registry
from crux_scaffold.errors import InvalidDropInError


# docstr-coverage:excused `TODO(AE-397): document GreeterOptions.`
class GreeterOptions(Options):
    greeting: str = "hello"


# docstr-coverage:excused `TODO(AE-397): document make_registry.`
def make_registry():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry: Registry[Component] = Registry("greeter")

    @registry.register
    # docstr-coverage:excused `TODO(AE-397): document Greeter.`
    class Greeter(Component):
        type_name = "greeter"
        Options = GreeterOptions

    return registry, Greeter


# docstr-coverage:excused `TODO(AE-397): document test_type_defaults_to_the_component_name_and_options_to_their_defaults.`
def test_type_defaults_to_the_component_name_and_options_to_their_defaults():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, greeter = make_registry()
    component = registry.create("greeter", {})
    assert isinstance(component, greeter)
    assert (component.name, component.options.greeting) == ("greeter", "hello")


# docstr-coverage:excused `TODO(AE-397): document test_explicit_type_and_options.`
def test_explicit_type_and_options():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, _ = make_registry()
    component = registry.create("welcome", {"type": "greeter", "greeting": "hi"})
    assert (component.name, component.options.greeting) == ("welcome", "hi")


# docstr-coverage:excused `TODO(AE-397): document test_unknown_type_lists_the_registered_types.`
def test_unknown_type_lists_the_registered_types():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, _ = make_registry()
    with pytest.raises(InvalidDropInError, match="unknown greeter type 'waver'; registered: greeter"):
        registry.create("wave", {"type": "waver"})


# docstr-coverage:excused `TODO(AE-397): document test_unknown_option_is_rejected_with_its_location.`
def test_unknown_option_is_rejected_with_its_location():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, _ = make_registry()
    with pytest.raises(InvalidDropInError, match="greeter 'greeter': greting: Extra inputs are not permitted"):
        registry.create("greeter", {"greting": "hi"})


# docstr-coverage:excused `TODO(AE-397): document test_a_different_class_cannot_take_a_registered_name.`
def test_a_different_class_cannot_take_a_registered_name():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, _ = make_registry()

    # docstr-coverage:excused `TODO(AE-397): document Impostor.`
    class Impostor(Component):
        type_name = "greeter"

    with pytest.raises(InvalidDropInError, match="already registered"):
        registry.register(Impostor)


# docstr-coverage:excused `TODO(AE-397): document test_re_registering_the_same_class_replaces_it.`
def test_re_registering_the_same_class_replaces_it():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    registry, greeter = make_registry()
    reloaded = type(
        "Greeter",
        (Component,),
        {"type_name": "greeter", "__module__": greeter.__module__, "__qualname__": greeter.__qualname__},
    )
    registry.register(reloaded)
    assert registry.get("greeter") is reloaded
