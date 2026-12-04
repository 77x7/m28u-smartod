// Dump every initialized memory block of the current program to <outdir>/<block>.bin and list them.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.mem.*;
import java.io.*;
public class DumpBlocks extends GhidraScript {
  public void run() throws Exception {
    String out = getScriptArgs()[0];
    new File(out).mkdirs();
    PrintWriter pw = new PrintWriter(new FileWriter(out + "/blocks.txt"));
    for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
      String line = b.getName()+" "+b.getStart()+" "+b.getEnd()+" size="+b.getSize()+" init="+b.isInitialized()+" overlay="+b.isOverlay()+" src="+b.getSourceName();
      pw.println(line); println(line);
      if (!b.isInitialized()) continue;
      byte[] buf = new byte[(int)b.getSize()];
      b.getBytes(b.getStart(), buf);
      try (FileOutputStream f = new FileOutputStream(out + "/" + b.getName().replaceAll("[^A-Za-z0-9_.-]","_") + ".bin")) { f.write(buf); }
    }
    pw.close();
  }
}
