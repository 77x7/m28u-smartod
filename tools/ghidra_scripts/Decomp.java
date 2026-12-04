// Decompile functions at given addresses. Args: outfile addr1 addr2 ... (hex, CODE space)
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.address.*;
import ghidra.app.cmd.function.CreateFunctionCmd;
import java.io.*;
public class Decomp extends GhidraScript {
  public void run() throws Exception {
    String[] a = getScriptArgs();
    PrintWriter pw = new PrintWriter(new FileWriter(a[0]));
    DecompInterface di = new DecompInterface();
    di.openProgram(currentProgram);
    AddressSpace code = currentProgram.getAddressFactory().getAddressSpace("CODE");
    for (int i = 1; i < a.length; i++) {
      Address ad = code.getAddress(Long.parseLong(a[i], 16));
      Function f = getFunctionAt(ad);
      if (f == null) {
        disassemble(ad);
        new CreateFunctionCmd(ad).applyTo(currentProgram);
        f = getFunctionAt(ad);
      }
      if (f == null) { pw.println("// no function at " + ad); continue; }
      DecompileResults r = di.decompileFunction(f, 120, monitor);
      pw.println("// ==== " + f.getName() + " @ " + f.getEntryPoint() + " body=" + f.getBody().getMinAddress() + "-" + f.getBody().getMaxAddress());
      pw.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// decompile failed: " + r.getErrorMessage());
    }
    pw.close();
  }
}
