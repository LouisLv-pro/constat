-- App du Dock pour Constat. Compilée par installer.sh (osacompile, mode « reste ouverte »).
-- Ouvrir : démarre les deux serveurs s'ils ne tournent pas, puis ouvre l'interface.
-- Recliquer sur l'icône : rouvre l'interface. Quitter : arrête les serveurs que l'app a lancés.

property adresse : "http://localhost:1420"

on serveurs(action)
	set script_ to quoted form of (POSIX path of (path to resource "serveurs.sh"))
	return do shell script "/bin/bash " & script_ & " " & action
end serveurs

on ouvrir()
	try
		serveurs("demarrer")
		open location adresse
		return true
	on error message_
		display dialog message_ with title "Constat" buttons {"OK"} default button "OK" with icon stop
		return false
	end try
end ouvrir

on run
	if not ouvrir() then quit
end run

on reopen
	ouvrir()
end reopen

on quit
	try
		serveurs("arreter")
	end try
	continue quit
end quit
