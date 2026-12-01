// PATH Java integration. Java 17+; use the same Python model as the other tabs.
// Each argument is passed separately: paths with spaces are not shell commands.
import java.io.IOException;
import java.util.Arrays;

public final class PathExample {
    public static void main(String[] args) {
        if (args.length < 2) {
            System.err.println("Usage: java PathExample PYTHON MODEL.py [model options]");
            System.exit(64);
        }
        Process child = null;
        try {
            child = new ProcessBuilder(Arrays.asList(args)).inheritIO().start();
            System.exit(child.waitFor());
        } catch (InterruptedException e) {
            if (child != null) {
                child.descendants().forEach(handle -> handle.destroyForcibly());
                child.destroyForcibly();
            }
            Thread.currentThread().interrupt();
            System.exit(130);
        } catch (IOException e) {
            System.err.println("Could not start PATH Python model: " + e.getMessage());
            System.exit(70);
        }
    }
}
