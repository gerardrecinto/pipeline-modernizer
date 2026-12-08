package demo;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class GreeterTest {
  @Test
  void greetsByName() {
    assertEquals("Hello, Ada", Greeter.greet("  Ada "));
  }

  @Test
  void fallsBackWhenNameMissing() {
    assertEquals("Hello, world", Greeter.greet(null));
    assertEquals("Hello, world", Greeter.greet("  "));
  }
}
