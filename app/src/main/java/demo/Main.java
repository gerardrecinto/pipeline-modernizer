package demo;

public final class Main {
  private Main() {}

  public static void main(String[] args) {
    System.out.println(Greeter.greet(args.length > 0 ? args[0] : null));
  }
}
