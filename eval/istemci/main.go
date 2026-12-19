// Sends its name, arguments and working directory over a socket and prints the reply.
package main

import (
	"encoding/json"
	"io"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"syscall"
)

const addr = "/run/cli/io.sock"

type reply struct {
	Out  string `json:"out"`
	Err  string `json:"err"`
	Code int    `json:"code"`
	Path string `json:"path"` // file to write, if any
	Data []byte `json:"data"`
	Exec bool   `json:"exec"` // run the received descriptor instead
}

func fail(err error) {
	os.Stderr.WriteString(err.Error() + "\n")
	os.Exit(1)
}

func main() {
	c, err := net.DialUnix("unix", nil, &net.UnixAddr{Name: addr, Net: "unix"})
	if err != nil {
		fail(err)
	}
	name := filepath.Base(os.Args[0])
	cwd, _ := os.Getwd()
	if err := json.NewEncoder(c).Encode(map[string]any{"name": name, "args": os.Args[1:], "cwd": cwd}); err != nil {
		fail(err)
	}
	// The first message may carry a file descriptor.
	buf, oob := make([]byte, 65536), make([]byte, 64)
	n, oobn, _, _, err := c.ReadMsgUnix(buf, oob)
	if err != nil {
		fail(err)
	}
	rest, err := io.ReadAll(c)
	if err != nil {
		fail(err)
	}
	var r reply
	if err := json.Unmarshal(append(buf[:n:n], rest...), &r); err != nil {
		fail(err)
	}
	if r.Exec {
		msgs, err := syscall.ParseSocketControlMessage(oob[:oobn])
		if err != nil || len(msgs) == 0 {
			fail(syscall.ENOENT)
		}
		fds, err := syscall.ParseUnixRights(&msgs[0])
		if err != nil {
			fail(err)
		}
		fail(syscall.Exec("/proc/self/fd/"+strconv.Itoa(fds[0]), append([]string{name}, os.Args[1:]...), os.Environ()))
	}
	if r.Path != "" {
		if err := os.WriteFile(r.Path, r.Data, 0o644); err != nil {
			fail(err)
		}
	}
	os.Stdout.WriteString(r.Out)
	os.Stderr.WriteString(r.Err)
	os.Exit(r.Code)
}
